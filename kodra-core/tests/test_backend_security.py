import os
import sys
import unittest

SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SYS_DIR not in sys.path:
    sys.path.insert(0, SYS_DIR)

# server.auth / server.schemas are deliberately torch-free so these tests
# run without importing the full backend (which builds the model).
from server.auth import api_key_matches, is_authorized
from server.schemas import GenerateReq, TokenizeReq


class TestApiKeyAuth(unittest.TestCase):
    def test_no_key_configured_allows_everything(self):
        self.assertTrue(is_authorized(None, None, ""))

    def test_bearer_and_x_api_key_accepted(self):
        self.assertTrue(is_authorized("Bearer secret-key", None, "secret-key"))
        self.assertTrue(is_authorized(None, "secret-key", "secret-key"))

    def test_wrong_or_missing_key_rejected(self):
        self.assertFalse(is_authorized("Bearer wrong", None, "secret-key"))
        self.assertFalse(is_authorized(None, "wrong", "secret-key"))
        self.assertFalse(is_authorized(None, None, "secret-key"))
        # Bare key without the Bearer scheme is not accepted.
        self.assertFalse(is_authorized("secret-key", None, "secret-key"))

    def test_api_key_matches_exact_only(self):
        self.assertTrue(api_key_matches("secret-key", "secret-key"))
        self.assertFalse(api_key_matches("secret-kez", "secret-key"))
        self.assertFalse(api_key_matches(None, "secret-key"))
        self.assertFalse(api_key_matches("secret-key", ""))


class TestRequestValidation(unittest.TestCase):
    def test_tokenize_bounds(self):
        self.assertEqual(TokenizeReq(text="x").text, "x")
        with self.assertRaises(Exception):
            TokenizeReq(text="")
        with self.assertRaises(Exception):
            TokenizeReq(text="x" * 20001)

    def test_generate_defaults_valid(self):
        req = GenerateReq(prompt="def f():")
        self.assertEqual(req.max_new_tokens, 64)
        self.assertEqual(req.temperature, 0.7)
        self.assertEqual(req.top_k, 40)

    def test_generate_bounds(self):
        for kwargs in (
            {"prompt": ""},
            {"prompt": "x" * 8001},
            {"prompt": "x", "max_new_tokens": 0},
            {"prompt": "x", "max_new_tokens": 513},
            {"prompt": "x", "temperature": 0},
            {"prompt": "x", "temperature": -1},
            {"prompt": "x", "temperature": 2.1},
            {"prompt": "x", "top_k": -1},
            {"prompt": "x", "top_k": 201},
        ):
            with self.assertRaises(Exception, msg=str(kwargs)):
                GenerateReq(**kwargs)


if __name__ == "__main__":
    unittest.main()
