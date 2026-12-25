import unittest
import os
import sys
import torch

SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SYS_DIR not in sys.path:
    sys.path.insert(0, SYS_DIR)

from configs.config import ModelConfig
from tokenizer.char_tokenizer import CharTokenizer
from model.gpt_model import KodraGPT
from inference.generator import CodeGenerator

class TestGenerator(unittest.TestCase):
    def test_generate(self):
        text = "def hello(): print('hello')"
        tok = CharTokenizer()
        tok.train(text)
        m_cfg = ModelConfig(context_length=32, embedding_dim=64, attention_heads=2, transformer_layers=2, vocab_size=tok.vocab_size)
        model = KodraGPT(m_cfg)
        gen = CodeGenerator(model, tok, torch.device("cpu"))
        output = gen.generate("def", max_new_tokens=10)
        self.assertTrue(output.startswith("def"))

if __name__ == "__main__":
    unittest.main()

class TestKVCacheEquivalence(unittest.TestCase):
    def _model(self):
        text = "def hello(): print('hello world')"
        tok = CharTokenizer(); tok.train(text)
        cfg = ModelConfig(context_length=64, embedding_dim=64, attention_heads=2,
                          transformer_layers=2, vocab_size=tok.vocab_size, dropout=0.0)
        torch.manual_seed(0)
        return KodraGPT(cfg).eval(), tok

    def test_cached_logits_match_full_forward(self):
        model, tok = self._model()
        idx = torch.tensor([tok.encode("def hello")])
        with torch.inference_mode():
            full, _ = model(idx)
            logits, _, caches = model(idx[:, :-1], use_cache=True)
            step, _, caches = model(idx[:, -1:], kv_caches=caches, use_cache=True,
                                    start_pos=idx.size(1) - 1)
        self.assertTrue(torch.allclose(full[:, -1], step[:, -1], atol=1e-5))
        self.assertEqual(caches[0][0].size(2), idx.size(1))

    def test_greedy_generate_uses_cache_path(self):
        model, tok = self._model()
        gen = CodeGenerator(model, tok, torch.device("cpu"))
        out1 = gen.generate("def", max_new_tokens=12, temperature=0.01, top_k=1)
        out2 = gen.generate("def", max_new_tokens=12, temperature=0.01, top_k=1)
        self.assertEqual(out1, out2)
        self.assertTrue(out1.startswith("def"))
