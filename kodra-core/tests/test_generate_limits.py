"""Torch-free guards for the Render generation-timeout fix."""
import os, sys, unittest
SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SYS_DIR not in sys.path:
    sys.path.insert(0, SYS_DIR)

class TestGenerateLimits(unittest.TestCase):
    def test_max_new_tokens_capped(self):
        try:
            from server.schemas import GenerateReq
        except Exception:
            self.skipTest("pydantic unavailable")
        self.assertEqual(GenerateReq(prompt="x", max_new_tokens=256).max_new_tokens, 256)
        with self.assertRaises(Exception):
            GenerateReq(prompt="x", max_new_tokens=512)

    def test_backend_caps_torch_threads_and_single_flight(self):
        src = open(os.path.join(SYS_DIR, "server", "backend.py")).read()
        self.assertIn("set_num_threads", src)
        self.assertIn("_generate_lock.acquire(blocking=False)", src)

    def test_generator_uses_kv_cache(self):
        src = open(os.path.join(SYS_DIR, "inference", "generator.py")).read()
        self.assertIn("use_cache=True", src)
        self.assertIn("inference_mode", src)

if __name__ == "__main__":
    unittest.main()
