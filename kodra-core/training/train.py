"""Train KodraGPT from a prepared corpus manifest.

Examples:
  # BPE (recommended for real training), Colab GPU:
  python -m training.train --manifest ../data/corpus/manifest.json \
      --tokenizer-type bpe --vocab-size 4096 --epochs 3 \
      --checkpoint_dir ../checkpoints --require-ready

  # Char (Phase 1 default):
  python -m training.train --manifest manifest.json --epochs 5

  # Resume:
  python -m training.train --manifest manifest.json --tokenizer-type bpe \
      --resume ../checkpoints/kodra_gpt_latest.pt --epochs 2
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from configs.config import load_config
from tokenizer.factory import build_tokenizer, load_tokenizer, save_tokenizer, tokenizer_to_dict
from datasets.corpus_pipeline import DatasetManifest, build_training_text
from datasets.dataset import create_dataloader
from model.gpt_model import KodraGPT
from training.readiness import check_serious_training_gate
from training.trainer import Trainer
from training.utils import set_seed, get_device


def main():
    parser = argparse.ArgumentParser(description="Train Kodra AI Causal GPT Model")
    parser.add_argument("--config", type=str, default="configs/default_config.json")
    parser.add_argument("--manifest", required=True, help="Path to a prepared corpus manifest.json")
    parser.add_argument("--tokenizer-type", choices=["char", "bpe"], default=None,
                        help="Overrides config tokenizer.type (default from config: char)")
    parser.add_argument("--vocab-size", type=int, default=None, help="BPE target vocab (default 4096)")
    parser.add_argument("--tokenizer", default=None,
                        help="Tokenizer artifact path (default: <checkpoint_dir>/kodra_tokenizer.json)")
    parser.add_argument("--epochs", type=int, default=5)
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--learning-rate", type=float, default=None)
    parser.add_argument("--context-length", type=int, default=None)
    parser.add_argument("--checkpoint_dir", type=str, default="checkpoints")
    parser.add_argument("--resume", default=None, help="Checkpoint .pt to resume from")
    parser.add_argument("--require-ready", action="store_true",
                        help="Refuse to train unless the serious-training readiness gate passes")
    args = parser.parse_args()

    with open(args.manifest, "r", encoding="utf-8") as f:
        manifest = DatasetManifest(**json.load(f))
    train_text = build_training_text(manifest, split="train")
    val_text = build_training_text(manifest, split="val")
    if not train_text.strip():
        raise ValueError("The manifest has no training text.")
    if not val_text.strip():
        raise ValueError("The manifest has no validation text; adjust the preparation split.")

    cfg = load_config(args.config)
    cfg.training.max_epochs = args.epochs
    if args.batch_size:
        cfg.training.batch_size = args.batch_size
    if args.learning_rate:
        cfg.training.learning_rate = args.learning_rate
    if args.context_length:
        cfg.model.context_length = args.context_length
    tokenizer_type = args.tokenizer_type or cfg.tokenizer.type
    vocab_size = args.vocab_size or cfg.tokenizer.vocab_size
    set_seed(cfg.training.seed)
    device = get_device()

    tokenizer_path = args.tokenizer or os.path.join(args.checkpoint_dir, "kodra_tokenizer.json")
    if os.path.exists(tokenizer_path):
        tokenizer = load_tokenizer(tokenizer_path)
        if tokenizer.tokenizer_type != tokenizer_type:
            raise ValueError(
                f"{tokenizer_path} is a '{tokenizer.tokenizer_type}' tokenizer but "
                f"--tokenizer-type={tokenizer_type}; delete it or pass a different --tokenizer path."
            )
        print(f"Loaded tokenizer from {tokenizer_path} ({tokenizer_type}, vocab={tokenizer.vocab_size})")
    else:
        tokenizer = build_tokenizer(tokenizer_type, vocab_size=vocab_size)
        print(f"Training {tokenizer_type} tokenizer on {len(train_text):,} chars...")
        if tokenizer_type == "bpe":
            tokenizer.train(train_text, vocab_size=vocab_size)
        else:
            tokenizer.train(train_text)
        save_tokenizer(tokenizer, tokenizer_path)
        print(f"Saved tokenizer to {tokenizer_path} (vocab={tokenizer.vocab_size})")
    cfg.model.vocab_size = tokenizer.vocab_size

    if args.require_ready:
        token_estimate = len(tokenizer.encode(train_text))
        report = check_serious_training_gate(
            train_text, val_text, token_estimate=token_estimate, tokenizer=tokenizer,
        )
        print(report.summary())
        if not report.passed:
            raise SystemExit("Readiness gate FAILED - not training. Fix blockers above.")

    train_loader = create_dataloader(train_text, tokenizer, cfg.model.context_length, cfg.training.batch_size)
    val_loader = create_dataloader(
        val_text, tokenizer, cfg.model.context_length, cfg.training.batch_size, shuffle=False,
    )
    model = KodraGPT(cfg.model)

    print(f"Starting Kodra AI Training on {device}...")
    print(f"Model Parameters: {model.count_parameters():,}")
    print(f"Tokenizer: {tokenizer_type} vocab={tokenizer.vocab_size} context={cfg.model.context_length}")

    manifest_id = f"{manifest.source}-seed{manifest.seed}-{manifest.created_at}"
    trainer = Trainer(
        model, cfg.training, train_loader, val_loader=val_loader, device=device,
        tokenizer_type=tokenizer.tokenizer_type, tokenizer_version=tokenizer.tokenizer_version,
        tokenizer_artifact=tokenizer_to_dict(tokenizer),
        dataset_manifest_id=manifest_id,
    )
    if args.resume:
        trainer.load_checkpoint(args.resume)
        print(f"Resumed from {args.resume} at step {trainer.step_count}")

    for epoch in range(1, args.epochs + 1):
        loss = trainer.train_epoch(epoch, total_steps=args.epochs * len(train_loader))
        val_loss = trainer.evaluate()
        trainer.save_latest_and_best(args.checkpoint_dir, val_loss=val_loss)
        # Keep the tokenizer artifact beside the checkpoint, always.
        save_tokenizer(tokenizer, os.path.join(args.checkpoint_dir, "kodra_tokenizer.json"))
        print(f"Epoch {epoch}/{args.epochs} | Loss: {loss:.4f} | Val loss: {val_loss:.4f}")

    print(f"Saved checkpoint to {os.path.join(args.checkpoint_dir, 'kodra_gpt_latest.pt')}")
    print(f"Saved tokenizer to {os.path.join(args.checkpoint_dir, 'kodra_tokenizer.json')}")


if __name__ == "__main__":
    main()
