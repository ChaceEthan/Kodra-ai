"""
Dashboard Agent Chat logic (torch-free, unit-testable).

The FastAPI endpoint in server/backend.py is a thin wrapper around
run_agent_task(); keeping the logic here means tests can drive it with a
ScriptedProvider and a temp workspace without importing torch or the
full backend.

Safety model for the web surface (stricter than the CLI, where a human
approves each tool call interactively):
- mode="ask" is read-only: mutating tools are denied outright.
- mode="run" only executes mutating tools when the user explicitly
  ticked "approve file changes" for that task (approve_mutations).
- run_terminal is NEVER approved from the web, regardless of mode or
  the approval checkbox.
- One run at a time per process; concurrent requests get AgentBusyError.
"""
import os
import re
import threading
from typing import Any, Callable, Dict, List, Optional

from agent.context import AgentContext
from agent.providers import ModelProvider
from agent.runtime import AgentRuntime
from server.friendly_errors import log_and_friendly, sanitize_steps

_run_lock = threading.Lock()

# Public Ask mode is step-capped server-side (gateway enforces the same).
ASK_MAX_STEPS = 8


def requires_api_key(mode: str) -> bool:
    """Auth split: read-only ask is public; anything else needs the key."""
    return mode != "ask"


def effective_max_steps(mode: str, requested: int) -> int:
    if mode == "ask":
        return max(1, min(requested, ASK_MAX_STEPS))
    return requested


_GREETINGS_EN = {
    "hi", "hello", "hey", "hiya", "yo", "hi there", "hello there",
    "hey there", "good morning", "good afternoon", "good evening",
    "bonjour", "salut", "hola",
}
_GREETINGS_RW = {
    "muraho", "bwakeye", "mwiriwe", "amakuru", "amahoro",
    "muraho neza", "bwakeye neza",
}


_SMALL_TALK = {
    "how are you", "how are you doing", "how are you today",
    "how is it going", "hows it going", "how do you feel",
    "are you ok", "are you okay", "whats up", "what is up",
    "amakuru yawe", "umeze ute", "umeze neza",
    "thank you", "thanks", "murakoze", "bye", "goodbye",
    "see you", "who are you", "what is your name",
    "what can you do",
}
_VAGUE = {
    "what", "why", "how", "when", "where", "who", "which", "huh",
    "ok", "okay", "yes", "no", "yeah", "yep", "nope", "hmm", "eh",
    "and", "so", "then", "really", "seriously",
}
_GREETING_PREFIX = re.compile(
    r"^(hi|hello|hey|muraho|bwakeye|mwiriwe|good morning|"
    r"good afternoon|good evening)[ ,]+(.+)$")


def greeting_reply(task: str) -> Optional[str]:
    """Instant reply for a greeting / small talk, else None.

    Saves a provider call (quota + latency) and tool use for
    "Hi" / "How are you"-style messages. Only matches short,
    small-talk-only text; real questions fall through to the agent.
    """
    if len(task.strip()) > 40:
        return None
    normalized = re.sub(r"[^a-zà-ÿ ]", "", task.lower()).strip()
    normalized = re.sub(r"\s+", " ", normalized)
    if normalized in _VAGUE:
        # "What" / "why" / "ok" alone: clarify instantly instead of
        # sending a content-free task to the agent, which used tools
        # and answered with meta commentary about the prompt.
        return (
            "Could you say a bit more? Ask me about the code — for "
            "example: \"How does training work in this project?\" — "
            "or switch to Build to create a website or app."
        )
    prefixed = _GREETING_PREFIX.match(normalized)
    core = prefixed.group(2) if prefixed else normalized
    if normalized in _GREETINGS_RW or normalized in _GREETINGS_EN:
        return (
            "Hi! I'm Kodra, an AI coding partner. Ask me about this "
            "codebase — for example: \"How does training work in this "
            "project?\" — or switch to Build to create a website or app."
        )
    if re.fullmatch(r"what (ca|can|could|do) you do( for me)?", core) or core in ("what do you do", "your capabilities", "help me"):
        return ("I'm Kodra, an AI coding partner. I can explain this "
                "codebase in Ask mode, build websites/apps in Build mode, and fix "
                "GitHub repos from the + menu.")
    if core in _SMALL_TALK or normalized in _SMALL_TALK:
        if core.startswith(("thank", "murakoze")):
            return "You're welcome! Ask me anything about the code, or switch to Build to create a website or app."
        if core in ("bye", "goodbye", "see you"):
            return "Goodbye! I'll be here when you need help with the code."
        if core in ("who are you", "what is your name", "what can you do"):
            return (
                "I'm Kodra, an AI coding partner. I can explain this "
                "codebase in Ask mode, build websites/apps in Build mode, and fix "
                "GitHub repos from the + menu."
            )
        return (
            "I'm doing great, thank you! I'm Kodra, ready to help "
            "with your code — ask me a question, or switch to Run "
            "mode to give me a task."
        )
    return None


# --- Project knowledge fast path -------------------------------------
# Regression (2026-12-27): the Ask example prompt "How does training
# work in this project?" intermittently returned the generic
# "couldn't complete that" failure. The question is deterministic
# project knowledge, but it was routed through the full tool loop:
# several provider calls reading TRAINING.md etc., any of which can
# time out / hit free-provider capacity, and a failed synthesis then
# surfaced as a generic failure. Example prompts must answer
# reliably, so known project questions answer instantly from the
# bundled documentation knowledge below - no provider call, no tool
# loop, no credit. Answers name the source files so users can verify.

def _normalize_question(task: str) -> str:
    text = re.sub(r"[^a-z0-9 ]", " ", (task or "").lower())
    return re.sub(r"\s+", " ", text).strip()


_TRAINING_ANSWER = (
    "Training in this project has three stages:\n\n"
    "1. **Pretraining** - KodraGPT, a small (~5.85M parameter) causal "
    "GPT written from scratch in PyTorch, is trained on a "
    "permissive-license Python code corpus "
    "(`scripts/download_corpus.py`). Text is tokenized with a "
    "byte-level BPE tokenizer (vocab 4096), and the model has a "
    "256-token context window. The usual route is the Colab notebook "
    "`notebooks/kodra_train_colab.ipynb` on a T4 GPU: download the "
    "corpus, train for a few epochs, and save checkpoints to Drive "
    "so they survive disconnects.\n"
    "2. **Instruction tuning (SFT)** - the pretrained checkpoint is "
    "fine-tuned on instruction/response examples "
    "(`scripts/make_instruction_dataset.py`) so it learns the shape "
    "of answering a request instead of only continuing code.\n"
    "3. **Tool-calling training** - deterministic agent trajectories "
    "(`kodra-core/datasets/tool_dataset.py`, see `TOOL_TRAINING.md`) "
    "teach the model to emit strict JSON tool calls or a final "
    "answer for the agent loop.\n\n"
    "The trained checkpoint is then served by the backend "
    "(`KODRA_CHECKPOINT_URL` on the host). Honest limit: at this "
    "scale KodraGPT learns syntax, format, and some tool JSON - it "
    "is not yet a reliable standalone coding assistant. Full guide: "
    "`TRAINING.md`."
)

_AGENT_LOOP_ANSWER = (
    "The agent loop (`kodra-core/agent/runtime.py`) runs one task as "
    "a bounded cycle:\n\n"
    "1. The model receives the task plus a small initial context "
    "(top-level listing, git status) and replies with ONE JSON step: "
    "either a tool call (`{\"tool\": ..., \"args\": ...}`) or "
    "`{\"final\": \"<answer>\"}`.\n"
    "2. `kodra-core/agent/planner.py` parses and validates that step "
    "against the tool catalog in `tool_registry.py`.\n"
    "3. Read-only tools (read/search/list) run immediately; mutating "
    "tools need approval, are denied outright in Ask mode, and "
    "`run_terminal` is never approved from the web.\n"
    "4. The tool result comes back as an observation, and the loop "
    "repeats until a final answer or the step cap. Near the cap the "
    "agent is told to stop exploring and summarize, and one "
    "final-only synthesis call turns gathered observations into an "
    "answer instead of a generic failure.\n\n"
    "GitHub Fix reuses the same loop inside a throwaway clone, then "
    "commits to a `kodra/fix-*` branch and opens a pull request."
)

_TOKENIZER_ANSWER = (
    "The tokenizer lives in `kodra-core/tokenizer/`:\n\n"
    "- `bpe_tokenizer.py` - `ByteLevelBPETokenizer`, the byte-level "
    "BPE tokenizer used by the trained checkpoints (vocab 4096, so "
    "common code fragments like `def` or `self.` are single tokens "
    "and the 256-token context covers roughly 4x more code than "
    "character-level).\n"
    "- `char_tokenizer.py` - `CharTokenizer`, the simple "
    "one-token-per-character tokenizer from phase 1.\n"
    "- `factory.py` - builds the right tokenizer from config / "
    "checkpoint metadata.\n\n"
    "The tokenizer artifact is embedded inside the checkpoint file, "
    "so serving always uses exactly the tokenizer the model trained "
    "with."
)

_RISK_ANSWER = (
    "From the project documentation and current architecture, the "
    "most important risk is **reliability of the agent brain**: "
    "KodraGPT itself is small (~5.85M parameters, 256-token "
    "context), so it learns syntax and tool-call format but not yet "
    "reliable coding logic. Ask/Run/GitHub Fix therefore depend on "
    "external model capacity, and when that capacity is busy or "
    "rate-limited, answers can slow down or fail - which is why "
    "example questions now answer from bundled project knowledge "
    "and failures return partial findings instead of a generic "
    "error.\n\n"
    "Other known risks, in order: free-tier hosting that sleeps and "
    "has an ephemeral disk (checkpoints and job state do not "
    "persist there; account data is in Postgres), GitHub Fix using "
    "one server-side token instead of per-user GitHub access, and "
    "email delivery needing a verified custom domain before it "
    "reaches every user. The scale-up path (larger context/model, "
    "more tool examples, long GPU training) is in `TOOL_TRAINING.md` "
    "and `kodra-core/ROADMAP.md`."
)

_OVERVIEW_ANSWER = (
    "Kodra is an AI-for-developers product built around KodraGPT, a "
    "small GPT model written from scratch in PyTorch "
    "(`kodra-core/model/`). Around it: a React/TypeScript chat "
    "dashboard (`src/`), an Express gateway (`server.ts`), and a "
    "FastAPI backend (`kodra-core/server/`).\n\n"
    "In the one main chat you can Ask questions about the codebase "
    "(read-only), Run tasks, and attach a GitHub repository to get "
    "a fix pushed as a pull request (optionally auto-merged, per "
    "task). There are user accounts, separate Kodra app and Kodra "
    "API subscriptions, and a public API (`POST "
    "/v1/chat/completions`, model `kodra-1`). See `README.md`, "
    "`API.md`, and `GITHUB_FIX.md`."
)

_GITHUB_FIX_ANSWER = (
    "GitHub Fix works from the main chat: tap **+**, choose **Fix a "
    "GitHub repo**, pick the repository, choose **Dry run**, **Open "
    "PR**, or **Open PR + Auto-merge**, check the \"Fix target\" "
    "line, and describe the task in plain words - no issue number "
    "needed. Kodra clones the repo server-side, runs the agent loop "
    "in that throwaway clone (terminal disabled, mutations only "
    "inside the clone), commits to a `kodra/fix-*` branch, pushes "
    "it, and opens a pull request in the same repository. With "
    "Auto-merge on for that task, it merges the PR into `main` "
    "right away; otherwise the PR waits for your review. The repo "
    "selection clears after sending so it never carries into the "
    "next task. Details: `GITHUB_FIX.md`."
)


_BUILD_ANSWER = (
    "Switch to **Build** mode at the top, describe the website or app you want - for example: \"Build a football news blog in Kinyarwanda\" or \"Build a landing page for my shop with a contact form\". Kodra builds it right here: you see a live preview, can ask for changes in the next message, view or download the HTML, and logged-in projects save to your account under **My projects**. To change an existing GitHub project instead, attach the repository with the **+** button (**Fix a GitHub repo**) and Kodra opens a pull request. Tip: one clear task at a time works best."
)

_FIX_REPO_ANSWER = (
    "To fix a bug in your GitHub repository:\n"
    "\n"
    "1. Tap **+** in the chat and choose **Fix a GitHub repo**.\n"
    "2. **Pick your repository** and check the **Fix target** line shows the right one.\n"
    "3. Choose how the fix lands: **Dry run** (preview only, nothing pushed), **Open PR** (Kodra pushes a branch and opens a pull request for your review), or **Open PR + Auto-merge** (merges into `main` for you).\n"
    "4. **Describe the bug in plain words** - what happens, what should happen, and any error message you saw. No issue number needed.\n"
    "\n"
    "Kodra works only on the repository you selected, and the selection clears after sending so the next task starts fresh. Review the pull request before merging unless you chose Auto-merge."
)

_EXPLAIN_ANSWER = (
    "Paste the code or the error message right here in chat and ask your question - for example:\n"
    "\n"
    "- \"Explain what this code does, step by step\"\n"
    "- \"Why am I getting this error, and how do I fix it?\"\n"
    "- \"What does this function return?\"\n"
    "\n"
    "**Ask** mode is perfect for this: it is read-only, so Kodra explains without changing anything. If you then want the fix applied to your project, attach your GitHub repository with the **+** button and describe the change, and Kodra will open a pull request with it."
)

_PLANS_ANSWER = (
    "Kodra has two separate subscriptions - buying one never includes the other:\n"
    "\n"
    "- **Kodra app** (Pro $19/month, Team $49/month) gives you access to use Kodra itself: Ask, Build, and GitHub Fix. It includes monthly credits (Pro 400, Team 1,200; Free 50) - an Ask question uses 1 credit, Build uses 5, and a GitHub Fix uses 10. Greetings are free.\n"
    "- **Kodra API** (Pro $19/month, Team $49/month) is for developers who want to call Kodra from their own code. Create a key under **API** with just a key name, copy it when it is shown, and call `POST /v1/chat/completions` with model `kodra-1`.\n"
    "\n"
    "Manage both under **Billing** in the tools menu - app billing and API billing are shown separately, and your plan badges open the matching section."
)

def knowledge_reply(task: str) -> Optional[str]:
    """Instant answer for known project questions, else None.

    Covers the Ask example prompts and close variants. Conservative
    matching: short questions about this project only, so real
    codebase questions still go through the agent loop.
    """
    q = _normalize_question(task)
    if not q or len(q) > 160:
        return None
    # User-facing example prompts first: "fix a bug in my GitHub
    # repository" must not fall into the internal bug/risk answer.
    if "build an app" in q or "build a website" in q or \
            ("use kodra" in q and "build" in q):
        return _BUILD_ANSWER
    if "fix a bug in my github" in q or \
            ("fix" in q and "github repository" in q and "how" in q):
        return _FIX_REPO_ANSWER
    if "explain code" in q or "explain this code" in q or \
            ("explain" in q and "error" in q and "kodra" in q):
        return _EXPLAIN_ANSWER
    if "plans" in q and "credits" in q or "kodra api work" in q or \
            ("credits" in q and "api" in q):
        return _PLANS_ANSWER
    if ("training" in q or "pretrain" in q or "fine tun" in q
            or "instruction tuning" in q or "how is kodra trained" in q
            or "how do you train" in q):
        return _TRAINING_ANSWER
    if "tokenizer" in q or "tokeniser" in q:
        return _TOKENIZER_ANSWER
    if "agent loop" in q or ("agent" in q and "architecture" in q) \
            or "how does the agent work" in q:
        return _AGENT_LOOP_ANSWER
    if ("bug" in q or "risk" in q) and any(
            w in q for w in ("important", "biggest", "main", "worst",
                             "codebase", "project", "this")):
        return _RISK_ANSWER
    if "github fix" in q or ("fix" in q and "github" in q and "how" in q):
        return _GITHUB_FIX_ANSWER
    if q in ("what is kodra", "what is this project",
             "explain this project", "project overview",
             "explain the architecture", "architecture of this project",
             "how does this project work", "what does kodra do"):
        return _OVERVIEW_ANSWER
    return None


_PROVIDER_NAMES = re.compile(
    r"gemini|groq|openrouter|llama|chatgpt|openai|claude|anthropic",
    re.IGNORECASE)


def clean_final_answer(text: str) -> str:
    """Drop lines that leak internal provider names to users.

    Live regression: an Ask answer ended with a note naming the
    external brain. Normal users must never see provider internals.
    """
    lines = [ln for ln in str(text or "").splitlines()
             if not _PROVIDER_NAMES.search(ln)]
    cleaned = "\n".join(lines).strip()
    return cleaned or str(text or "").strip()


def partial_answer_from_steps(steps) -> Optional[str]:
    """Useful partial answer from gathered observations, else None.

    When synthesis fails after the agent already read files, the
    user should see what was found - not a generic failure.
    """
    snippets = []
    for step in steps or []:
        if not isinstance(step, dict) or step.get("type") != "observation":
            continue
        if step.get("status") not in ("ok", None):
            continue
        obs = str(step.get("observation") or "")
        if "\ndata:\n" in obs:
            obs = obs.split("\ndata:\n", 1)[1]
        elif obs.startswith("Observation:"):
            continue
        obs = clean_final_answer(obs).strip()
        if len(obs) >= 120:
            snippets.append(obs[:900])
    if not snippets:
        return None
    body = "\n\n".join(snippets[-2:])
    return ("Here's what I found in the codebase:\n\n" + body +
            "\n\nI couldn't finish the full answer this time - "
            "ask a follow-up about any part above and I'll continue "
            "from there.")


class AgentBusyError(RuntimeError):
    """Another agent run is already in progress."""


def make_approval_callback(mode: str, approve_mutations: bool) -> Callable[[str, Dict[str, Any], str], bool]:
    """Approval decision for one web-submitted task. Pure and testable."""
    def approve(tool_name: str, args: Dict[str, Any], rationale: str) -> bool:
        if tool_name == "run_terminal":
            return False  # never from the web, no exceptions
        return mode == "run" and bool(approve_mutations)
    return approve


def run_agent_task(
    task: str,
    mode: str,
    approve_mutations: bool,
    max_steps: int,
    provider: ModelProvider,
    workspace: str,
    trained_checkpoint_loaded: bool = False,
    lock_wait_seconds: Optional[float] = None,
    images: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """Run one agent task and return a JSON-ready result dict.

    Raises AgentBusyError if another run holds the lock. Ask waits a
    short queue window instead of instant 409: a slow provider step
    (e.g. Gemini 503 -> fallback) can hold the lock past the moment a
    normal sequential user sends their next question.
    """
    if images:
        # Image attached: answer about the IMAGE only. Never run
        # codebase tools/inspection (Isaac's screenshot was ignored
        # and Kodra described its own workspace instead), and never
        # serve an instant knowledge reply. Vision failure is an
        # honest error, not a codebase fallback.
        from agent.providers import ProviderError
        from server.vision import IMAGE_READ_ERROR, answer_image_question
        try:
            answer = answer_image_question(provider, task, images)
        except ProviderError:
            return {
                "success": False,
                "status": "provider_error",
                "message": IMAGE_READ_ERROR,
                "final_answer": IMAGE_READ_ERROR,
                "steps": [],
                "mode": mode,
                "provider_mode": "kodra",
                "last_brain": None,
                "vision": True,
            }
        answer = clean_final_answer(answer) or IMAGE_READ_ERROR
        return {
            "success": bool(answer) and answer != IMAGE_READ_ERROR,
            "status": "completed" if answer != IMAGE_READ_ERROR
                      else "provider_error",
            "message": answer,
            "final_answer": answer,
            "steps": [],
            "mode": mode,
            "provider_mode": "kodra",
            "last_brain": None,
            "vision": True,
        }
    if mode == "ask":
        known = knowledge_reply(task)
        if known is not None:
            return {
                "success": True,
                "status": "completed",
                "message": known,
                "final_answer": known,
                "steps": [],
                "mode": mode,
                "provider_mode": "kodra",
                "last_brain": None,
            }
    if lock_wait_seconds is None:
        if mode == "ask":
            try:
                lock_wait_seconds = float(os.environ.get(
                    "KODRA_ASK_LOCK_WAIT_SECONDS", "25"))
            except ValueError:
                lock_wait_seconds = 25.0
        else:
            lock_wait_seconds = 0.0
    if lock_wait_seconds > 0:
        acquired = _run_lock.acquire(timeout=lock_wait_seconds)
    else:
        acquired = _run_lock.acquire(blocking=False)
    if not acquired:
        raise AgentBusyError("An agent task is already running. Wait for it to finish, then retry.")
    try:
        context = AgentContext.build(
            workspace,
            trained_checkpoint_loaded=(
                trained_checkpoint_loaded or provider.has_trained_checkpoint()),
            external_model_provider=bool(getattr(provider, "is_external", False)),
        )
        runtime = AgentRuntime(context)
        result = runtime.run_task(
            task,
            provider,
            approval_callback=make_approval_callback(mode, approve_mutations),
            max_steps=effective_max_steps(mode, max_steps),
            read_only=(mode == "ask"),
        )
        if result.status == "completed":
            message = clean_final_answer(result.message)
            final_answer = clean_final_answer(
                result.final_answer or result.message)
        else:
            # Detailed diagnostics stay in server logs; users get a
            # short friendly message with no provider internals.
            if result.status == "provider_error":
                # All brains failed (quota/busy/timeout): say so
                # honestly instead of blaming the task size.
                import logging
                logging.getLogger("kodra.accounts").warning(
                    "kodra provider_error type=%s detail=%s",
                    type(result.message).__name__,
                    str(result.message)[:500])
                message = "Kodra is busy right now. Try again in a minute."
            else:
                message = log_and_friendly(
                    f"status={result.status}: {result.message}")
            final_answer = message
            if mode == "ask":
                partial = partial_answer_from_steps(result.steps)
                if partial is not None:
                    return {
                        "success": True,
                        "status": "completed",
                        "message": partial,
                        "final_answer": partial,
                        "steps": sanitize_steps(result.steps),
                        "mode": mode,
                        "provider_mode": "kodra",
                        "last_brain": None,
                    }
        return {
            "success": result.status == "completed",
            "status": result.status,
            "message": message,
            "final_answer": final_answer,
            "steps": sanitize_steps(result.steps),
            "mode": mode,
            # Never tell users which internal model answered.
            "provider_mode": "kodra",
            "last_brain": None,
        }
    finally:
        _run_lock.release()
