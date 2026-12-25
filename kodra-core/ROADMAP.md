# Kodra AI - Product & Capabilities Roadmap

This document outlines the multi-phase evolution strategy for **Kodra AI**, moving from a transparent educational PyTorch core to a production-grade coding assistant and autonomous developer agent.

---

## Roadmap Phases

### Phase 1: Kodra Core (Current)
- [x] Causal GPT PyTorch Architecture (~4.83M params)
- [x] Modular Tokenizer & Data Loader
- [x] AdamW + Cosine Annealing Trainer
- [x] Autoregressive Code Generator
- [x] Interactive Dashboard & Visualizers
- [x] Comprehensive Unit Test Suite

### Phase 2: Kodra Agent (In progress)
- [ ] Multi-file Workspace Context Window (partial: loop starts from a
      directory listing + git status and explores via read/search tools;
      no vector retrieval yet)
- [x] Tool Execution Engine (approval-gated file/patch/test tools;
      shell tool exists but is disabled by default)
- [x] Autonomous Planning & Reasoning Loops (implemented with an external
      model provider, Gemini; KodraGPT itself is not instruction-tuned
      enough to drive the loop yet)
- [x] Agent CLI (`python -m agent.cli run|ask|tools|status`)
- [ ] Fast API & WebSocket Agent Protocol (status endpoint only)

### Phase 3: Kodra for VS Code (Future)
- [ ] Native VS Code Extension
- [ ] Ghost-text Inline Code Completion
- [ ] Sidebar Chat Interface
- [ ] Local & Remote Model Endpoint Sync

---

*Note: Kodra Agent and Kodra for VS Code names are reserved for roadmap planning.*
