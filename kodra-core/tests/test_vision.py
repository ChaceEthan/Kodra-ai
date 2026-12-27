"""PR #91: real image understanding.

Isaac attached a screenshot in Ask; Kodra ignored it and inspected
its own codebase. These tests pin: validation, Gemini inline_data
payload, non-vision brains skipped, image-Ask routing with no tools,
honest failure, and Build design-reference description.
"""
import base64
import json
import os
import sys
import unittest
from unittest import mock

SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SYS_DIR not in sys.path:
    sys.path.insert(0, SYS_DIR)

from agent.providers import (FallbackChainProvider, GeminiProvider,
                             OpenRouterProvider, ProviderError,
                             ScriptedProvider, model_supports_vision)
from server.agent_api import run_agent_task
from server.vision import (IMAGE_READ_ERROR, ImageValidationError,
                           describe_images_for_build, validate_images)

PNG_1PX = base64.b64encode(base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "Xw8AAwMCAO+ip1sAAAAASUVORK5CYII=")).decode()


def _img(name="shot.png", mime="image/png", data=PNG_1PX):
    return {"name": name, "mime_type": mime, "data": data}


class TestValidateImages(unittest.TestCase):
    def test_valid_png_jpg_normalized(self):
        out = validate_images([_img()])
        self.assertEqual(out[0]["mime_type"], "image/png")
        jpg = base64.b64encode(b"\xff\xd8\xff\xe0" + b"\x00" * 20).decode()
        out = validate_images([_img("a.jpg", "image/jpg", jpg)])
        self.assertEqual(out[0]["mime_type"], "image/jpeg")

    def test_rejects_too_many_wrong_type_bad_magic_oversize(self):
        with self.assertRaises(ImageValidationError):
            validate_images([_img()] * 4)
        with self.assertRaises(ImageValidationError):
            validate_images([_img("a.gif", "image/gif")])
        with self.assertRaises(ImageValidationError):
            validate_images([_img(data=base64.b64encode(b"notpng").decode())])
        big = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * (4 * 1024 * 1024)).decode()
        with self.assertRaises(ImageValidationError):
            validate_images([_img(data=big)])
        with self.assertRaises(ImageValidationError):
            validate_images([_img(data="!!!not-base64!!!")])
        self.assertEqual(validate_images(None), [])


class TestProviderPayloads(unittest.TestCase):
    def test_gemini_inline_data_parts(self):
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["body"] = json.loads(request.data.decode("utf-8"))
            payload = {"candidates": [{"content": {"parts": [
                {"text": "The screenshot shows a login page."}]}}]}
            raw = json.dumps(payload).encode()

            class R:
                def read(self):
                    return raw

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False
            return R()

        provider = GeminiProvider(api_key="test-key", model="gemini-test")
        with mock.patch("agent.providers.urllib.request.urlopen",
                        fake_urlopen):
            out = provider.complete("sys", [{
                "role": "user", "content": "problems?",
                "images": [{"mime_type": "image/png", "data": PNG_1PX}]}])
        self.assertIn("login page", out)
        parts = captured["body"]["contents"][0]["parts"]
        self.assertEqual(parts[0], {"text": "problems?"})
        self.assertEqual(parts[1]["inline_data"],
                         {"mime_type": "image/png", "data": PNG_1PX})

    def test_openrouter_text_model_skipped_for_vision(self):
        self.assertFalse(model_supports_vision("openrouter/free"))
        self.assertFalse(model_supports_vision("llama-3.3-70b-versatile"))
        self.assertTrue(model_supports_vision("qwen/qwen2.5-vl-72b"))
        provider = OpenRouterProvider(api_key="k", model="openrouter/free")
        with self.assertRaises(ProviderError) as ctx:
            provider.complete("sys", [{
                "role": "user", "content": "hi",
                "images": [{"mime_type": "image/png", "data": PNG_1PX}]}])
        self.assertIn("does not support vision", str(ctx.exception))

    def test_chain_skips_kodra_for_images(self):
        scripted = ScriptedProvider(["vision answer"])
        chain = FallbackChainProvider([
            ("kodra", lambda: (_ for _ in ()).throw(
                AssertionError("kodra must not be built for images"))),
            ("gemini", lambda: scripted)])
        out = chain.complete("sys", [{
            "role": "user", "content": "hi",
            "images": [{"mime_type": "image/png", "data": PNG_1PX}]}])
        self.assertEqual(out, "vision answer")


class TestImageAskRouting(unittest.TestCase):
    def test_image_ask_no_tools_answers_about_image(self):
        provider = ScriptedProvider([
            "Visible problems: overlapping header text and a "
            "broken poster image."])
        result = run_agent_task(
            "Tell me the problems about this web app", "ask", False, 8,
            provider, workspace="/nonexistent-workspace",
            images=validate_images([_img()]))
        self.assertTrue(result["success"])
        self.assertIn("overlapping header", result["final_answer"])
        self.assertEqual(result["steps"], [])
        # Exactly one provider call, carrying the image, with the
        # image-only instruction (no codebase/workspace inspection).
        self.assertEqual(len(provider.calls), 1)
        call = provider.calls[0]
        self.assertIn("ONLY from what is actually visible",
                      call["system_prompt"])
        self.assertEqual(call["messages"][0]["images"][0]["data"],
                         PNG_1PX)

    def test_image_ask_failure_is_honest_not_codebase(self):
        class Failing(ScriptedProvider):
            def complete(self, system_prompt, messages):
                raise ProviderError("quota")

        result = run_agent_task(
            "Tell me the problems about this web app", "ask", False, 8,
            Failing([]), workspace="/nonexistent-workspace",
            images=validate_images([_img()]))
        self.assertFalse(result["success"])
        self.assertEqual(result["final_answer"], IMAGE_READ_ERROR)
        self.assertNotIn("workspace", result["final_answer"].lower())

    def test_build_description_step(self):
        provider = ScriptedProvider([
            "Layout: dark hero, top nav, card grid, cyan accents."])
        desc = describe_images_for_build(
            provider, validate_images([_img()]))
        self.assertIn("dark hero", desc)
        self.assertIn("images", provider.calls[0]["messages"][0])


if __name__ == "__main__":
    unittest.main()
