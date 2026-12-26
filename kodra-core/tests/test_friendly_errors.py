import os
import sys
import unittest

SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SYS_DIR not in sys.path:
    sys.path.insert(0, SYS_DIR)

from server.friendly_errors import friendly_error, is_safe_user_text, sanitize_steps

INTERNAL_SAMPLE = (
    "KodraGPT local step failed (Task context (192 tokens) exceeds "
    "KodraGPT's 256-token window); Gemini fallback also failed: "
    "finishReason=MALFORMED_FUNCTION_CALL; promptTokenCount=800"
)


class TestFriendlyErrors(unittest.TestCase):
    def test_internal_error_becomes_friendly(self):
        msg = friendly_error(INTERNAL_SAMPLE)
        self.assertTrue(is_safe_user_text(msg))
        self.assertIn("smaller", msg)

    def test_quota_is_busy(self):
        self.assertIn("busy", friendly_error("HTTP 429 quota exceeded"))
        self.assertIn("busy", friendly_error("Gemini step failed (RESOURCE_EXHAUSTED)"))
        self.assertIn("busy", friendly_error("status=provider_error: unavailable"))

    def test_sanitize_steps_strips_brain_and_detail(self):
        steps = sanitize_steps([
            {"type": "provider_error", "step": 1,
             "message": INTERNAL_SAMPLE, "brain": "gemini"},
            {"type": "tool_request", "tool": "read_file", "brain": "kodra"},
        ])
        blob = str(steps)
        self.assertNotIn("gemini", blob.lower())
        self.assertNotIn("MALFORMED", blob)


if __name__ == "__main__":
    unittest.main()
