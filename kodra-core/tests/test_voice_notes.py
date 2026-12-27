"""PR #96: voice notes - record, transcribe, answer/build."""
import base64
import json
import os
import sys
import unittest

SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SYS_DIR not in sys.path:
    sys.path.insert(0, SYS_DIR)

from agent.providers import (FallbackChainProvider, GeminiProvider,
                             OpenRouterProvider, ProviderError,
                             ScriptedProvider)
from server.voice_notes import (AudioValidationError, transcribe_audio,
                                validate_audio)

WEBM = base64.b64encode(b"\x1a\x45\xdf\xa3" + b"\x00" * 64).decode()
MP4 = base64.b64encode(b"\x00\x00\x00\x18ftypM4A " + b"\x00" * 32).decode()
WAV = base64.b64encode(b"RIFF\x24\x00\x00\x00WAVE" + b"\x00" * 32).decode()
OGG = base64.b64encode(b"OggS" + b"\x00" * 32).decode()


def _audio(mime="audio/webm", data=WEBM, duration=12):
    return {"mime_type": mime, "data": data,
            "duration_seconds": duration}


class TestValidateAudio(unittest.TestCase):
    def test_valid_formats_and_codecs_param(self):
        self.assertEqual(validate_audio(_audio())["mime_type"],
                         "audio/webm")
        self.assertEqual(
            validate_audio(_audio("audio/webm;codecs=opus"))["mime_type"],
            "audio/webm")
        self.assertEqual(validate_audio(_audio("audio/mp4", MP4))
                         ["mime_type"], "audio/mp4")
        self.assertEqual(validate_audio(_audio("audio/x-wav", WAV))
                         ["mime_type"], "audio/wav")
        self.assertEqual(validate_audio(_audio("audio/ogg", OGG))
                         ["mime_type"], "audio/ogg")
        self.assertIsNone(validate_audio(None))

    def test_rejects_wrong_type_magic_duration_oversize(self):
        with self.assertRaises(AudioValidationError):
            validate_audio(_audio("audio/mpeg"))
        with self.assertRaises(AudioValidationError):
            validate_audio(_audio(data=base64.b64encode(
                b"notaudio").decode()))
        with self.assertRaises(AudioValidationError):
            validate_audio(_audio(duration=300))
        big = base64.b64encode(
            b"\x1a\x45\xdf\xa3" + b"\x00" * (6 * 1024 * 1024)).decode()
        with self.assertRaises(AudioValidationError):
            validate_audio(_audio(data=big))
        with self.assertRaises(AudioValidationError):
            validate_audio(_audio(data="!!!bad!!!"))


class FakeProvider:
    def __init__(self, text):
        self.text = text
        self.seen = None

    def complete(self, system, messages):
        self.seen = (system, messages)
        return self.text


class TestTranscribe(unittest.TestCase):
    def test_transcript_only_and_audio_message(self):
        provider = FakeProvider("  Ndashaka kubaka website  ")
        out = transcribe_audio(provider, validate_audio(_audio()))
        self.assertEqual(out, "Ndashaka kubaka website")
        msg = provider.seen[1][0]
        self.assertEqual(msg["audio"]["mime_type"], "audio/webm")
        self.assertIn("ONLY", provider.seen[0])

    def test_inaudible_raises_never_invents(self):
        with self.assertRaises(ValueError):
            transcribe_audio(FakeProvider("[inaudible]"),
                             validate_audio(_audio()))
        with self.assertRaises(ValueError):
            transcribe_audio(FakeProvider("   "),
                             validate_audio(_audio()))


class TestProviderAudio(unittest.TestCase):
    def _messages(self):
        return [{"role": "user", "content": "Transcribe.",
                 "audio": {"mime_type": "audio/webm", "data": WEBM}}]

    def test_gemini_inline_data_audio(self):
        provider = GeminiProvider(api_key="test-key")
        request = provider._build_request("sys", self._messages())
        body = json.loads(request.data.decode())
        parts = body["contents"][0]["parts"]
        self.assertEqual(parts[1]["inline_data"]["mime_type"],
                         "audio/webm")
        self.assertEqual(parts[1]["inline_data"]["data"], WEBM)

    def test_openrouter_skips_audio_honestly(self):
        provider = OpenRouterProvider(api_key="test-key")
        with self.assertRaises(ProviderError):
            provider._build_request("sys", self._messages())

    def test_chain_skips_kodra_for_audio(self):
        scripted = ScriptedProvider(["transcript text"])
        chain = FallbackChainProvider([
            ("kodra", lambda: (_ for _ in ()).throw(
                AssertionError("kodra must be skipped for audio"))),
            ("gemini", lambda: scripted),
        ])
        out = chain.complete("sys", self._messages())
        self.assertEqual(out, "transcript text")


if __name__ == "__main__":
    unittest.main()
