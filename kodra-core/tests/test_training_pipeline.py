"""Torch-free tests: corpus download filtering, checkpoint URL fetch,
tokenizer factory/config. Run: python -m unittest tests.test_training_pipeline"""
import io
import json
import os
import sys
import tempfile
import unittest

SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SYS_DIR not in sys.path:
    sys.path.insert(0, SYS_DIR)

from configs.config import TokenizerConfig, load_config
from datasets.corpus_pipeline import DatasetManifest, build_training_text
from datasets.download_corpus import (
    PERMISSIVE_LICENSES, accept_record, build_rows_url, download_corpus,
)
from server.checkpoint_fetch import ensure_file_from_url, is_valid_checkpoint_url
from tokenizer.factory import (
    build_tokenizer, load_tokenizer, save_tokenizer,
    tokenizer_from_dict, tokenizer_to_dict,
)

GOOD_CODE = "def add(a, b):\n    return a + b\n\n" + "# comment line\n" * 30


def fake_opener_factory(rows):
    def opener(request, timeout=60):
        payload = json.dumps({"rows": [{"row": r} for r in rows]}).encode()
        return io.BytesIO(payload)
    return opener


class TestCorpusFiltering(unittest.TestCase):
    def test_permissive_kept_copyleft_rejected(self):
        seen = set()
        self.assertIsNotNone(accept_record(
            {"content": GOOD_CODE, "license": "mit"}, PERMISSIVE_LICENSES, seen))
        self.assertIsNone(accept_record(
            {"content": GOOD_CODE + "\n# x", "license": "gpl-3.0"}, PERMISSIVE_LICENSES, seen))

    def test_dedupe_and_secret_and_short(self):
        seen = set()
        row = {"content": GOOD_CODE, "license": "apache-2.0"}
        self.assertIsNotNone(accept_record(row, PERMISSIVE_LICENSES, seen))
        self.assertIsNone(accept_record(row, PERMISSIVE_LICENSES, seen))  # duplicate
        secret = {"content": GOOD_CODE + "\napi_key = 'sk-1234567890abcdefghij'\n", "license": "mit"}
        self.assertIsNone(accept_record(secret, PERMISSIVE_LICENSES, set()))
        self.assertIsNone(accept_record(
            {"content": "x=1", "license": "mit"}, PERMISSIVE_LICENSES, set()))

    def test_rows_url(self):
        url = build_rows_url("transformersbook/codeparrot", "default", "train", 0, 100)
        self.assertIn("datasets-server.huggingface.co/rows", url)
        self.assertIn("dataset=transformersbook%2Fcodeparrot", url)

    def test_download_writes_manifest_and_splits(self):
        rows = [
            {"content": GOOD_CODE + f"\n# file {i}\n" + "x = 1\n" * i, "license": "mit",
             "repo_name": "a/b", "path": f"f{i}.py"}
            for i in range(40)
        ] + [{"content": GOOD_CODE, "license": "gpl-3.0"}]
        with tempfile.TemporaryDirectory() as d:
            summary = download_corpus(
                d, max_mb=0.01, opener=fake_opener_factory(rows), stride=1,
            )
            self.assertGreater(summary["kept_files"], 0)
            with open(summary["manifest"], encoding="utf-8") as f:
                manifest = DatasetManifest(**json.load(f))
            self.assertIn("huggingface:", manifest.source)
            self.assertTrue(build_training_text(manifest, split="train"))
            self.assertTrue(os.path.isfile(os.path.join(d, "train.txt")))


class TestCheckpointFetch(unittest.TestCase):
    def test_url_validation(self):
        self.assertTrue(is_valid_checkpoint_url("https://huggingface.co/x/y/resolve/main/k.pt"))
        self.assertFalse(is_valid_checkpoint_url("http://example.com/k.pt"))
        self.assertFalse(is_valid_checkpoint_url(""))
        self.assertFalse(is_valid_checkpoint_url("not a url"))

    def test_download_atomic_and_skip_existing(self):
        calls = []

        def opener(request, timeout=120):
            calls.append(request.full_url)
            return io.BytesIO(b"checkpoint-bytes")

        with tempfile.TemporaryDirectory() as d:
            dest = os.path.join(d, "sub", "kodra_gpt_latest.pt")
            self.assertTrue(ensure_file_from_url("https://example.com/k.pt", dest, opener=opener))
            with open(dest, "rb") as f:
                self.assertEqual(f.read(), b"checkpoint-bytes")
            # Second call: file exists, no re-download.
            self.assertTrue(ensure_file_from_url("https://example.com/k.pt", dest, opener=opener))
            self.assertEqual(len(calls), 1)

    def test_failure_is_nonfatal(self):
        def opener(request, timeout=120):
            raise OSError("network down")

        with tempfile.TemporaryDirectory() as d:
            dest = os.path.join(d, "k.pt")
            self.assertFalse(ensure_file_from_url("https://example.com/k.pt", dest, opener=opener))
            self.assertFalse(os.path.exists(dest))


class TestTokenizerFactoryAndConfig(unittest.TestCase):
    def test_bpe_dict_roundtrip(self):
        tok = build_tokenizer("bpe", vocab_size=400)
        tok.train(GOOD_CODE * 20)
        restored = tokenizer_from_dict(tokenizer_to_dict(tok))
        text = "def add(a, b):\n    return a + b"
        self.assertEqual(restored.encode(text), tok.encode(text))
        self.assertEqual(restored.decode(restored.encode(text)), text)
        self.assertEqual(restored.vocab_size, tok.vocab_size)

    def test_char_save_load_sniffing(self):
        tok = build_tokenizer("char")
        tok.train(GOOD_CODE)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "tok.json")
            save_tokenizer(tok, path)
            loaded = load_tokenizer(path)
            self.assertEqual(loaded.tokenizer_type, "char")
            self.assertEqual(loaded.vocab_size, tok.vocab_size)

    def test_config_parsing(self):
        cfg = load_config()
        self.assertEqual(cfg.tokenizer.type, "char")  # default unchanged
        self.assertEqual(TokenizerConfig(type="BPE", vocab_size=4096).type, "bpe")
        with self.assertRaises(ValueError):
            TokenizerConfig(type="wordpiece")
        with self.assertRaises(ValueError):
            build_tokenizer("wordpiece")


if __name__ == "__main__":
    unittest.main()
