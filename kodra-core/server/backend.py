import logging
import os
import re
import sys
import time
import threading
import subprocess
import torch
from typing import Optional, List, Dict, Any
from fastapi import Body, Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse

# Add parent directory to sys.path so modules can be imported
SYS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SYS_DIR not in sys.path:
    sys.path.insert(0, SYS_DIR)

from configs.config import load_config, Config
from configs.env import load_runtime_config
from configs.model_sizes import get_model_size
from tokenizer.char_tokenizer import CharTokenizer
from tokenizer.factory import build_tokenizer, load_tokenizer, tokenizer_from_dict, tokenizer_to_dict
from server.checkpoint_fetch import ensure_file_from_url
from datasets.sample_code import SAMPLE_CODE_CORPUS
from datasets.dataset import create_dataloader
from model.gpt_model import KodraGPT
from training.trainer import Trainer
from inference.generator import CodeGenerator
from training.utils import get_device, set_seed
from server.auth import is_authorized
from server.schemas import AgentRunReq, GenerateReq, GitHubFixReq, TokenizeReq

RUNTIME = load_runtime_config(kodra_core_dir=SYS_DIR)

# Torch defaults to one thread per host core. On a fractional-CPU host
# (Render free is ~0.1 CPU but the machine has many cores) that massively
# oversubscribes and generation thrashes for minutes. Cap it; override
# with KODRA_TORCH_THREADS on bigger hosts.
try:
    torch.set_num_threads(max(1, int(os.environ.get("KODRA_TORCH_THREADS", "1"))))
except Exception:
    pass
try:
    torch.set_num_interop_threads(1)
except Exception:
    pass

logging.basicConfig(level=getattr(logging, RUNTIME.log_level.upper(), logging.INFO))
logger = logging.getLogger("kodra.backend")

app = FastAPI(title="Kodra AI Agent Backend API", version="1.0.0")

# CORS: only the explicitly configured origins are allowed. Credentials are
# only enabled when we have a concrete origin list (never alongside "*",
# which browsers reject anyway and which would be an unrestricted-CORS
# footgun in production).
_wildcard_cors = "*" in RUNTIME.allowed_origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if _wildcard_cors else RUNTIME.allowed_origins,
    allow_credentials=not _wildcard_cors,
    allow_methods=["*"],
    allow_headers=["*"],
)
logger.info("CORS allowed origins: %s", RUNTIME.allowed_origins)

CHECKPOINT_DIR = RUNTIME.checkpoint_dir
LATEST_CKPT_PATH = os.path.join(CHECKPOINT_DIR, "kodra_gpt_latest.pt")
_SERVER_START_TIME = time.time()


# --- Global System State ---
class SystemState:
    def __init__(self):
        set_seed(42)
        self.device = get_device(RUNTIME.device)

        try:
            model_size_spec = get_model_size(RUNTIME.model_size)
            self.config: Config = Config(model=model_size_spec.config)
        except KeyError:
            logger.warning("Unknown KODRA_MODEL_SIZE=%r, falling back to default_config.json", RUNTIME.model_size)
            self.config = load_config()

        # Durable checkpoint/tokenizer: Render disk is ephemeral, so fetch
        # from KODRA_CHECKPOINT_URL / KODRA_TOKENIZER_URL once at startup
        # (see TRAINING.md). Failure is non-fatal and honestly reported.
        os.makedirs(CHECKPOINT_DIR, exist_ok=True)
        if RUNTIME.checkpoint_url:
            if ensure_file_from_url(RUNTIME.checkpoint_url, LATEST_CKPT_PATH):
                logger.info("Checkpoint available at %s", LATEST_CKPT_PATH)
            else:
                logger.warning("KODRA_CHECKPOINT_URL set but download failed; starting untrained")
        tokenizer_file = os.path.join(CHECKPOINT_DIR, "kodra_tokenizer.json")
        if RUNTIME.tokenizer_url:
            ensure_file_from_url(RUNTIME.tokenizer_url, tokenizer_file)

        # Tokenizer + architecture: a checkpoint with an embedded tokenizer
        # is authoritative (exact tokenizer/config it trained with). Next
        # an explicit tokenizer file, else Phase 1 char on the sample corpus.
        self.tokenizer = None
        ckpt_peek = self._peek_checkpoint()
        if ckpt_peek and ckpt_peek.get("tokenizer"):
            try:
                self.tokenizer = tokenizer_from_dict(ckpt_peek["tokenizer"])
                for field_name in ("vocab_size", "context_length", "embedding_dim",
                                   "transformer_layers", "attention_heads", "dropout"):
                    value = (ckpt_peek.get("config") or {}).get(field_name)
                    if value is not None:
                        setattr(self.config.model, field_name, value)
                logger.info("Using tokenizer embedded in checkpoint (%s)", self.tokenizer.tokenizer_type)
            except Exception as e:
                logger.warning("Embedded checkpoint tokenizer unusable: %s", e)
                self.tokenizer = None
        if self.tokenizer is None:
            explicit = RUNTIME.tokenizer_path or (tokenizer_file if os.path.isfile(tokenizer_file) else "")
            if explicit and os.path.isfile(explicit):
                try:
                    self.tokenizer = load_tokenizer(explicit)
                except Exception as e:
                    logger.warning("Tokenizer file %s unusable: %s", explicit, e)
        if self.tokenizer is None:
            self.tokenizer = build_tokenizer(RUNTIME.tokenizer_type)
            self.tokenizer.train(SAMPLE_CODE_CORPUS)
        self.tokenizer_type = self.tokenizer.tokenizer_type
        self.config.model.vocab_size = self.tokenizer.vocab_size

        # Model - initialized with random weights until/unless a trained
        # checkpoint is loaded. These are two distinct states and must never
        # be conflated in API responses.
        self.model = KodraGPT(self.config.model)
        self.model.to(self.device)
        self.model_initialized = True
        self.trained_checkpoint_loaded = False

        # Dataset and DataLoader
        self.train_loader = create_dataloader(
            text=SAMPLE_CODE_CORPUS,
            tokenizer=self.tokenizer,
            context_length=self.config.model.context_length,
            batch_size=self.config.training.batch_size,
        )

        # Trainer and Generator
        self.trainer = Trainer(
            self.model, self.config.training, self.train_loader,
            device=self.device, tokenizer_type=self.tokenizer_type,
            tokenizer_version=self.tokenizer.tokenizer_version,
            tokenizer_artifact=tokenizer_to_dict(self.tokenizer),
        )
        self.generator = CodeGenerator(self.model, self.tokenizer, self.device)

        # Training loop management. _state_lock guards every transition of
        # training_running/current_epoch so concurrent start/stop/reset/
        # generate requests cannot race each other.
        self._state_lock = threading.Lock()
        self.training_running = False
        self.training_thread: Optional[threading.Thread] = None
        self.current_epoch = 0
        self.last_test_run: Optional[Dict[str, Any]] = None
        # Cache for has_compatible_checkpoint(), keyed by (path, mtime, size)
        # so status/generate/metrics don't reload the checkpoint every call.
        self._ckpt_lock = threading.Lock()
        self._ckpt_cache_key: Optional[tuple] = None
        self._ckpt_cache_value: bool = False
        # Single-flight generation: a gateway timeout does not cancel the
        # backend work, so retries would otherwise stack concurrent
        # generations on a tiny CPU and all of them time out.
        self._generate_lock = threading.Lock()

        # Load a trained checkpoint eagerly if one already exists, so status
        # fields are accurate from the very first request.
        if self.has_compatible_checkpoint():
            try:
                self.trainer.load_checkpoint(LATEST_CKPT_PATH)
                self.trained_checkpoint_loaded = True
                logger.info("Loaded trained checkpoint from %s", LATEST_CKPT_PATH)
            except Exception as e:
                logger.warning("Found a checkpoint but failed to load it: %s", e)

    def _peek_checkpoint(self):
        """weights_only peek at checkpoint metadata (tokenizer/config)."""
        try:
            return torch.load(LATEST_CKPT_PATH, map_location="cpu", weights_only=True)
        except Exception:
            return None

    def has_compatible_checkpoint(self) -> bool:
        try:
            stat = os.stat(LATEST_CKPT_PATH)
        except OSError:
            return False
        cache_key = (LATEST_CKPT_PATH, stat.st_mtime, stat.st_size)
        with self._ckpt_lock:
            if self._ckpt_cache_key == cache_key:
                return self._ckpt_cache_value
        compatible = self._check_checkpoint_compatible()
        with self._ckpt_lock:
            self._ckpt_cache_key = cache_key
            self._ckpt_cache_value = compatible
        return compatible

    def _check_checkpoint_compatible(self) -> bool:
        try:
            # weights_only=True: a checkpoint file must never be able to
            # execute arbitrary code just by being inspected.
            ckpt = torch.load(LATEST_CKPT_PATH, map_location="cpu", weights_only=True)
            if ckpt.get("tokenizer_type", "char") != self.tokenizer_type:
                return False
            # Architecture must match too, not just the tokenizer: switching
            # KODRA_MODEL_SIZE with an old checkpoint present is incompatible.
            ckpt_config = ckpt.get("config") or {}
            for field in (
                "vocab_size",
                "context_length",
                "embedding_dim",
                "transformer_layers",
                "attention_heads",
            ):
                actual = ckpt_config.get(field, ckpt.get(field))
                if actual is not None and actual != getattr(self.config.model, field):
                    return False
            return True
        except Exception:
            return False


state = SystemState()


def _register_local_provider() -> None:
    """Agent local brain reuses this process's model/tokenizer/generator
    (never a second copy). Generation shares the single-flight lock with
    /api/generate and is refused while training mutates the weights;
    hybrid mode then falls back to Gemini."""
    from agent.local_kodra import make_local_provider, register_shared_local_provider
    from agent.providers import KodraLocalError

    def generate(prompt: str, max_new_tokens: int, temperature: float) -> str:
        with state._state_lock:
            if state.training_running:
                raise KodraLocalError("Training is running; local KodraGPT generation is unavailable.")
        if not state._generate_lock.acquire(blocking=False):
            raise KodraLocalError("A KodraGPT generation is already running.")
        try:
            if state.has_compatible_checkpoint() and not state.trained_checkpoint_loaded:
                state.trainer.load_checkpoint(LATEST_CKPT_PATH)
                state.trained_checkpoint_loaded = True
            full = state.generator.generate(
                prompt=prompt, max_new_tokens=max_new_tokens,
                temperature=max(temperature, 0.01), top_k=1)
        finally:
            state._generate_lock.release()
        decoded_prompt = state.tokenizer.decode(state.tokenizer.encode(prompt))
        return full[len(decoded_prompt):] if full.startswith(decoded_prompt) else full

    register_shared_local_provider(make_local_provider(
        generate, tokenizer=state.tokenizer,
        context_length=state.config.model.context_length,
        trained_checkpoint_loaded=lambda: state.trained_checkpoint_loaded))


_register_local_provider()


# --- Auth ---
# Request models live in server/schemas.py (validated, torch-free).
def require_api_key(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> None:
    """FastAPI dependency for mutating endpoints. No-op when KODRA_API_KEY
    is unset (local dev); otherwise requires Bearer/X-API-Key, mirroring
    the Express gateway so direct backend access is protected too."""
    if not is_authorized(authorization, x_api_key, RUNTIME.api_key):
        raise HTTPException(status_code=401, detail="Unauthorized")


# --- Routes ---
@app.get("/api/health")
def health():
    """Real runtime state - every field reflects actual backend/model state,
    never a hard-coded success value."""
    return {
        "success": True,
        "status": "ok",
        "product": "Kodra AI Agent",
        "backend": True,
        "model_initialized": state.model_initialized,
        "trained_checkpoint_loaded": state.trained_checkpoint_loaded,
        "training_running": state.training_running,
        "device": str(state.device),
        "uptime_sec": round(time.time() - _SERVER_START_TIME, 1),
    }


@app.get("/api/status")
def get_status():
    param_cnt = state.model.count_parameters()
    has_ckpt = state.has_compatible_checkpoint()

    return {
        "success": True,
        "product": "Kodra AI Agent",
        "model": "Kodra GPT",
        "device": str(state.device),
        "param_count": param_cnt,
        "tokenizer_type": state.tokenizer_type,
        "model_size": RUNTIME.model_size,
        "config": {
            "context_length": state.config.model.context_length,
            "embedding_dim": state.config.model.embedding_dim,
            "attention_heads": state.config.model.attention_heads,
            "transformer_layers": state.config.model.transformer_layers,
            "vocab_size": state.config.model.vocab_size,
        },
        "indicators": {
            # These are true once this endpoint can respond, since the model,
            # tokenizer, and dataset are all initialized synchronously at
            # backend startup (see SystemState.__init__).
            "backend_connected": True,
            "model_initialized": state.model_initialized,
            # A model being *initialized* (random weights) is NOT the same
            # as having *trained* weights loaded - never conflate these.
            "trained_checkpoint_loaded": state.trained_checkpoint_loaded,
            "dataset_loaded": state.train_loader is not None,
            "training_running": state.training_running,
            "checkpoint_available": has_ckpt,
            "inference_available": state.model_initialized,
        },
    }


@app.get("/api/health/readiness")
def health_readiness():
    """Phase 10 release readiness: config presence only (booleans,
    counts, sandbox-vs-live), storage kind, build commit, and the
    honest blocker list. Never exposes a secret value, and never
    declares production approval - that is the owner's decision."""
    from server.release_readiness import release_readiness
    return release_readiness()


@app.get("/api/agent/status")
def agent_status():
    """Real, unembellished status of the Kodra Agent and its brain:
    KODRA_AGENT_PROVIDER=gemini|kodra|hybrid (default gemini). Local
    KodraGPT tool-calling is experimental (256-token context)."""
    from agent.providers import (
        ProviderError,
        configured_fallback_providers,
        last_brain_used,
        v3_status,
        resolve_provider_mode,
    )
    from agent.runtime import KODRA_AGENT_RUNTIME_STATUS
    from agent.tool_registry import TOOL_REGISTRY

    try:
        provider_mode = resolve_provider_mode()
        mode_error = None
    except ProviderError as e:
        provider_mode, mode_error = "invalid", str(e)
    from server.emailer import EmailSender
    # Boolean only: is RESEND_API_KEY loaded in this process?
    email_configured = EmailSender().configured
    gemini_configured = bool(os.environ.get("GEMINI_API_KEY"))
    groq_configured = bool(os.environ.get("GROQ_API_KEY"))
    openrouter_configured = bool(os.environ.get("OPENROUTER_API_KEY"))
    external_configured = (gemini_configured or groq_configured
                           or openrouter_configured)
    kodra_ready = bool(state.trained_checkpoint_loaded)
    provider_configured = {
        "gemini": external_configured,
        "kodra": kodra_ready,
        "hybrid": external_configured or kodra_ready,
    }.get(provider_mode, False)
    return {
        "success": True,
        "tools_implemented": sorted(TOOL_REGISTRY.keys()),
        "runtime_loop_status": KODRA_AGENT_RUNTIME_STATUS,
        "runtime_loop_note": (
            "Brain: KODRA_AGENT_PROVIDER=gemini (default), kodra "
            "(experimental local checkpoint, 256-token context, strict "
            "JSON steps), or hybrid (KodraGPT first). External fallback "
            "chain Gemini -> Groq -> OpenRouter (configured keys only) "
            "applies in gemini and hybrid modes, e.g. on Gemini quota."
        ),
        "agent_loop_provider": provider_mode,
        "provider_mode": provider_mode,
        "provider_mode_error": mode_error,
        "last_brain_used": last_brain_used(),
        "email_configured": email_configured,
        "gemini_configured": gemini_configured,
        "groq_configured": groq_configured,
        "openrouter_configured": openrouter_configured,
        # Configured external brains in fallback order (names only).
        "fallback_providers": configured_fallback_providers(),
        "kodra_v3": v3_status(),
        "kodra_checkpoint_loaded": kodra_ready,
        "kodra_context_length": state.config.model.context_length,
        # Boolean only - never expose the key itself.
        "provider_configured": provider_configured,
        "require_tool_approval": RUNTIME.require_tool_approval,
        "enable_terminal_tools": RUNTIME.enable_terminal_tools,
        "autonomous_mutation_requires_trained_checkpoint": True,
        "autonomous_mutation_requires_trained_checkpoint_or_external_provider": True,
        "repository_vector_index_status": "NOT_YET_IMPLEMENTED",
        # "postgres" = keys/claims persistent (DATABASE_URL set);
        # "file" = ephemeral JSON fallback. Kind only, never the URL.
        "storage": _storage_kind(),
        # Deploy verification: Render injects RENDER_GIT_COMMIT; lets us
        # prove which commit is live instead of guessing from timing.
        "build_commit": os.environ.get("RENDER_GIT_COMMIT", "")[:12] or None,
        "vector_db_provider": RUNTIME.vector_db_provider,
    }


@app.post("/api/agent/run")
def agent_run(
    request: Request,
    req: AgentRunReq,
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
):
    """Dashboard Agent Chat: run one agent task server-side.

    Auth split: Ask mode is read-only and public (gateway rate-limits
    it); Run mode can change files and requires KODRA_API_KEY, checked
    here as well as at the gateway so direct backend access is safe.

    Sync def on purpose - FastAPI runs it in a threadpool, so the
    blocking provider/tool loop does not stall the event loop. The
    workspace is the repo root (parent of kodra-core); on hosted
    deployments (Render) that filesystem is ephemeral. Logic and the
    approval rules live in server/agent_api.py.
    """
    from agent.providers import ProviderError, build_provider
    from server.agent_api import (
        AgentBusyError,
        greeting_reply,
        knowledge_reply,
        normalize_intelligence,
        requires_api_key,
        run_agent_task,
    )
    intelligence = normalize_intelligence(
        getattr(req, "intelligence_mode", "auto"))
    raw_request_id = str(getattr(req, "client_request_id", "") or "")
    ask_request_id = raw_request_id if re.fullmatch(
        r"[A-Za-z0-9_-]{8,80}", raw_request_id) else None

    # Trivial greetings and known project questions (the Ask example
    # prompts) answer instantly from bundled knowledge, free: no
    # provider call, no credit, no quota - they must never fail with
    # a generic error when external capacity is busy.
    from server.vision import ImageValidationError, validate_images
    try:
        images = validate_images(
            [img.model_dump() if hasattr(img, "model_dump")
             else dict(img) for img in (req.images or [])])
    except ImageValidationError as e:
        raise HTTPException(status_code=422, detail=str(e))
    from server.voice_notes import AudioValidationError, validate_audio
    try:
        audio = validate_audio(
            req.audio.model_dump() if req.audio is not None else None)
    except AudioValidationError as e:
        raise HTTPException(status_code=422, detail=str(e))
    # Instant replies only when no image/voice is attached: those
    # must be answered from the media, never canned knowledge.
    if req.mode == "ask" and not images and not audio:
        # Greetings free in both modes; Deep Think bypasses canned
        # knowledge so it really analyzes (PR #109).
        reply = greeting_reply(req.task) or (
            knowledge_reply(req.task) if intelligence == "auto" else None)
        if reply is not None:
            return {
                "success": True,
                "status": "completed",
                "message": reply,
                "final_answer": reply,
                "steps": [],
                "mode": req.mode,
                "provider_mode": "kodra",
                "last_brain": None,
                "instant": True,
                "intelligence_mode": intelligence,
                "reasoning_passes": 0,
                "credits_charged": 0,
            }

    if requires_api_key(req.mode):
        denied = _require_paid_app_or_admin(request, authorization,
                                            x_api_key)
        if denied is not None:
            return denied

    # Pricing safety: logged-in app users spend credits (Ask=1,
    # Run=5) under a hard monthly spend cap, reserved BEFORE work
    # starts. Admin KODRA_API_KEY and anonymous Ask (gateway
    # rate-limited) bypass credits.
    # Deep Think runs two reasoning passes: 3 credits (shown in the
    # composer before sending). Auto Ask stays 1.
    action = ("run" if requires_api_key(req.mode)
              else "ask_deep" if intelligence == "deep" else "ask")
    meter_user, denied = _reserve_app_credits(
        request, authorization, x_api_key, action,
        request_id=ask_request_id)
    if denied is not None:
        return denied

    try:
        provider = build_provider()  # KODRA_AGENT_PROVIDER
    except ProviderError as e:
        _settle_app_credits(meter_user, action, 0.0, refund=True,
                            request_id=ask_request_id)
        from server.friendly_errors import log_and_friendly
        raise HTTPException(status_code=503,
                            detail=log_and_friendly(str(e)))
    from server.usage_meter import MeteringProvider
    metered = MeteringProvider(provider)
    workspace = os.path.abspath(os.path.join(SYS_DIR, ".."))
    task_text = req.task
    transcript = None
    if audio:
        # Voice note: transcribe first, then answer the spoken
        # question. Failure is honest + refunded, never invented.
        from server.voice_notes import VOICE_READ_ERROR, transcribe_audio
        try:
            transcript = transcribe_audio(metered, audio)
        except Exception:
            _settle_app_credits(meter_user, action, 0.0, refund=True,
                            request_id=ask_request_id)
            raise HTTPException(status_code=503,
                                detail=VOICE_READ_ERROR)
        typed = task_text.strip()
        task_text = (transcript if typed in ("", "Voice message")
                     else f"{typed}\n\n[Voice message transcript:\n"
                          f"{transcript}]")
    try:
        result = run_agent_task(
            task_text,
            req.mode,
            req.approve_mutations,
            req.max_steps,
            metered,
            workspace,
            trained_checkpoint_loaded=state.trained_checkpoint_loaded,
            images=images or None,
            intelligence=intelligence,
        )
    except AgentBusyError as e:
        _settle_app_credits(meter_user, action, 0.0, refund=True,
                            request_id=ask_request_id)
        raise HTTPException(status_code=409, detail=str(e))
    # Vision failure: honest error, credits refunded (no codebase
    # fallback answer was produced).
    if transcript:
        result["transcript"] = transcript
    # A failed Ask/Deep Think answer is refunded in full.
    ask_failed = not result.get("success")
    credits = _settle_app_credits(
        meter_user, action, 0.0 if ask_failed else metered.cost_usd,
        refund=ask_failed, request_id=ask_request_id)
    result["credits_charged"] = (
        0 if ask_failed or meter_user is None
        else {"ask": 1, "ask_deep": 3, "run": 5}.get(action, 0))
    if credits is not None:
        result["credits"] = credits
    return result



# --- Build mode v1: describe a website/app, preview it here ---
@app.get("/api/build/templates/catalog")
def build_template_catalog(authorization: Optional[str] = Header(default=None),
                           x_api_key: Optional[str] = Header(default=None)):
    """Admin-only Template Control Centre data (Phase 1): template,
    module and knowledge inventory. Normal users never see it."""
    denied = _admin_denied(authorization, x_api_key)
    if denied is not None:
        return denied
    from server.build_api import template_catalog
    catalog = template_catalog()
    try:
        catalog["knowledge"]["learning"] = \
            _get_storage().outcome_stats()
    except Exception:
        pass
    try:
        from server.orchestrator import job_stats
        jobs = _get_storage().job_list_all()
        catalog.setdefault("orchestration", {})["jobs"] = job_stats(jobs)
        stats = job_stats(jobs)
        catalog.setdefault("qa", {})["stats"] = {
            "generation_jobs": stats.get("total", 0),
            "by_status": stats.get("by_status", {})}
    except Exception:
        pass
    try:
        catalog.setdefault("intelligence", {})["feedback"] = \
            _get_storage().feedback_stats()
    except Exception:
        pass
    try:
        from server.release_readiness import release_summary
        catalog["release"] = release_summary()
    except Exception:
        pass
    return catalog


@app.get("/api/build/intelligence/dataset.jsonl")
def build_dataset_download(
        authorization: Optional[str] = Header(default=None),
        x_api_key: Optional[str] = Header(default=None)):
    """Admin-only cleaned JSONL dataset (verified sources only)."""
    denied = _admin_denied(authorization, x_api_key)
    if denied is not None:
        return denied
    from server.intelligence_engine import dataset_jsonl
    return HTMLResponse(
        content=dataset_jsonl(), media_type="application/x-ndjson",
        headers={"Content-Disposition":
                 "attachment; filename=kodra-dataset.jsonl"})


@app.post("/api/build/feedback")
def build_feedback(payload: Dict[str, Any] = Body(default={})):
    """Anonymized build feedback: rating/category/consent only.
    Prompt/code/comment fields are dropped server-side."""
    import uuid as _uuid
    from server.intelligence_engine import validate_feedback
    try:
        record = validate_feedback(payload or {})
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    record["id"] = _uuid.uuid4().hex
    record["created_at"] = time.time()
    try:
        _get_storage().feedback_insert(record)
    except Exception:
        raise HTTPException(status_code=503,
                            detail="Kodra is busy right now. "
                                   "Try again in a minute.")
    return {"ok": True, "stored": "rating/category/consent only"}


@app.post("/api/build/generate")
def build_generate(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
):
    """Generate/update a single-file HTML project.

    Anyone may preview (gateway rate-limits); logged-in users
    (including Free, 50 credits) spend 5 credits under the spend cap
    and the project auto-saves to their account. Anonymous previews
    are not saved - the response says so, friendly.
    """
    from agent.providers import ProviderError, build_provider
    from server.build_api import (
        BuildFailed, MAX_PROJECTS_PER_USER, blueprint_for,
        generate_build, new_project, project_memory, public_project,
        select_engine_plan)
    from server.orchestrator import (
        advance_job, blueprint_summary, new_job, public_job,
        snapshot_project)
    from server.usage_meter import MeteringProvider

    prompt = str(payload.get("prompt") or "").strip()
    from server.voice_notes import AudioValidationError, validate_audio
    try:
        build_audio = validate_audio(payload.get("audio"))
    except AudioValidationError as e:
        raise HTTPException(status_code=422, detail=str(e))
    # PR #90: long specs are preserved in full (structured summary
    # only for provider context) - never silently truncated.
    # A voice note may carry the whole prompt (placeholder text).
    if (not prompt and not build_audio) or len(prompt) > 12000:
        raise HTTPException(
            status_code=422,
            detail="Describe the website or app you want Kodra to "
                   "build (up to 12,000 characters).")
    from server.vision import ImageValidationError, validate_images
    try:
        build_images = validate_images(payload.get("images"))
    except ImageValidationError as e:
        raise HTTPException(status_code=422, detail=str(e))
    user = _session_user(request)
    storage = _get_storage()
    current_html = payload.get("current_html")
    project = None
    project_id = payload.get("project_id")
    if project_id and user:
        project = storage.project_get(str(project_id))
        if project and project.get("user_id") == user["id"]:
            current_html = project.get("html")
        else:
            project = None
    if current_html is not None and (
            not isinstance(current_html, str)
            or len(current_html) > 200_000):
        current_html = None

    # PR #108: Auto Build plans internally and starts at once;
    # Plan First generates nothing (and charges nothing) until the
    # user approves the structured plan. Enforced server-side so a
    # repeated/stray request cannot skip approval. The client
    # request id makes double taps / refresh resends idempotent.
    from server.usage_meter import build_mode_error
    build_mode = payload.get("build_mode") or "auto"
    mode_error = build_mode_error(build_mode,
                                  payload.get("plan_approved"))
    if mode_error:
        raise HTTPException(status_code=422, detail=mode_error)
    raw_request_id = str(payload.get("client_request_id") or "")
    build_request_id = raw_request_id if re.fullmatch(
        r"[A-Za-z0-9_-]{8,80}", raw_request_id) else None
    meter_user, denied = _reserve_app_credits(
        request, authorization, x_api_key, "build",
        request_id=build_request_id)
    if denied is not None:
        return denied
    memory = (project or {}).get("memory") if project else None
    transcript = None
    metered_pre = None
    if build_audio:
        # Voice note: transcribe first so plan/blueprint/build all
        # follow what was actually spoken. Honest error + refund.
        from server.voice_notes import VOICE_READ_ERROR, transcribe_audio
        try:
            metered_pre = MeteringProvider(build_provider())
            transcript = transcribe_audio(metered_pre, build_audio)
        except Exception:
            _settle_app_credits(meter_user, "build", 0.0, refund=True,
                            request_id=build_request_id)
            raise HTTPException(status_code=503,
                                detail=VOICE_READ_ERROR)
        prompt = (transcript if prompt in ("", "Voice message")
                  else f"{prompt}\n\n[Voice message transcript:\n"
                       f"{transcript}]")
    plan = select_engine_plan(prompt)
    blueprint = blueprint_for(prompt, plan)
    # Persistent generation job (owner-only; anonymous previews are
    # not stored). Blueprint agents that already ran for real:
    # requirements/architecture/template/uiux.
    job = None
    if user and blueprint:
        try:
            job = new_job(user["id"], prompt, blueprint,
                          project.get("id") if project else None)
            advance_job(job, ["requirements", "architecture",
                              "template", "uiux"],
                        running_agent="frontend")
            storage.job_insert(job)
        except Exception:
            job = None

    def _finish_job(status, attempts=None, report=None, error=None):
        if not job:
            return
        try:
            done = ["requirements", "architecture", "template",
                    "uiux", "frontend", "backend", "database",
                    "integration", "security", "testing"]
            if attempts and attempts > 1:
                done.append("repair")
            if status == "completed":
                done.append("deployment")
            advance_job(job, done if status == "completed" else
                        done[:4], status=status, attempts=attempts,
                        completeness_report=report, error=error)
            storage.job_update(job)
        except Exception:
            pass

    def _record_outcome(success):
        # Continuous learning stats only: template/style/outcome.
        # No prompt text, no private code, no user identity.
        try:
            import time as _t, uuid as _u
            storage.outcome_insert({
                "id": _u.uuid4().hex, "success": bool(success),
                "template": plan["template"],
                "style": (plan.get("design") or {}).get("id"),
                "industry_pack": plan.get("industry_pack"),
                "knowledge_ids": plan.get("knowledge_ids") or [],
                "at": _t.time()})
        except Exception:
            pass

    try:
        metered = metered_pre or MeteringProvider(build_provider())
        if build_images:
            # Design reference: vision description step first; the
            # description joins the prompt, image bytes are not
            # stored. Failure is honest - never build blind and
            # claim the reference was used.
            from server.vision import (IMAGE_READ_ERROR,
                                       describe_images_for_build)
            try:
                description = describe_images_for_build(
                    metered, build_images)
            except ProviderError:
                _finish_job("failed", error="image unreadable")
                _record_outcome(False)
                _settle_app_credits(meter_user, "build", 0.0,
                                    refund=True,
                                    request_id=build_request_id)
                raise HTTPException(status_code=503,
                                    detail=IMAGE_READ_ERROR)
            if description:
                prompt = (prompt + "\n\n[Design reference image "
                          "description - match this layout/style, do "
                          "not copy branding:\n" + description[:3000]
                          + "]")
        result = generate_build(metered, prompt, current_html, memory)
    except (ProviderError, BuildFailed) as e:
        # Distinct honest kind (capacity/timeout/incomplete), never
        # one collapsed "busy - tap Allow" (PR #102). Credits are
        # refunded and the project record is otherwise untouched:
        # an ungenerated app stays Not started, a generated app
        # keeps its working HTML. Only the failed prompt is saved
        # so Retry build survives a refresh.
        from server.build_api import (BUILD_FAILURE_MESSAGES,
                                      classify_provider_failure)
        kind = (e.kind if isinstance(e, BuildFailed)
                else classify_provider_failure(e))
        _finish_job("failed", error=kind)
        _record_outcome(False)
        _settle_app_credits(meter_user, "build", 0.0, refund=True,
                            request_id=build_request_id)
        import logging
        logging.getLogger("kodra.accounts").warning(
            "kodra build failed kind=%s: %s", kind, str(e)[:300])
        if project:
            try:
                project["last_build_prompt"] = prompt[:12000]
                project["last_build_error_kind"] = kind
                storage.project_update(project)
            except Exception:
                pass
        raise HTTPException(
            status_code=503 if kind in ("capacity", "timeout")
            else 502,
            detail=BUILD_FAILURE_MESSAGES.get(
                kind, BUILD_FAILURE_MESSAGES["invalid"]))
    _record_outcome(True)
    credits = _settle_app_credits(meter_user, "build", metered.cost_usd,
                                  request_id=build_request_id)

    saved = False
    saved_project = None
    if user:
        try:
            import time as _time
            if project:
                snapshot_project(project)
                # A name the user chose (New Project / rename) is
                # never overwritten by generation.
                keep_title = (project.get("title")
                              if project.get("title_custom")
                              else result["title"])
                project.update(title=keep_title, prompt=prompt,
                               readiness_status=None,
                               last_build_prompt="",
                               last_build_error_kind=None,
                               html=result["html"],
                               memory=project_memory(
                                   prompt, project.get("memory")),
                               updated_at=_time.time())
                saved = storage.project_update(project)
                saved_project = project if saved else None
            elif len(storage.project_list(user["id"])) < MAX_PROJECTS_PER_USER:
                record = new_project(user["id"], result["title"],
                                     prompt, result["html"],
                                     project_type=str(
                                         payload.get("project_type")
                                         or "auto"))
                storage.project_insert(record)
                saved = True
                saved_project = record
        except Exception as e:  # preview still works if saving fails
            import logging
            logging.getLogger("kodra.accounts").warning(
                "kodra build save failed type=%s", type(e).__name__)
    report = result.get("completeness")
    _finish_job("completed", attempts=result.get("attempts"),
                report=report)
    # Phase 06: generated backend for the ZIP when the blueprint
    # needs one (management/ecommerce/SaaS); static sites get none.
    backend_pkg = {"needed": False, "files": {}}
    try:
        from server.backend_engine import generate_backend
        backend_pkg = generate_backend(blueprint, result["title"],
                                       prompt)
    except Exception:
        pass
    # Phase 07: full QA report (HTML + backend package) for the
    # preview Quality panel + downloadable test report.
    qa_report = result.get("qa")
    try:
        from server.qa_engine import run_qa
        qa_report = run_qa(result["html"], blueprint, backend_pkg)
    except Exception:
        pass
    return {
        "success": True,
        "build_mode": build_mode,
        "title": result["title"],
        "html": result["html"],
        "backend": backend_pkg,
        "orchestration": {
            "blueprint": (blueprint_summary(blueprint)
                          if blueprint else None),
            "completeness": report,
            "qa": qa_report,
            "attempts": result.get("attempts"),
            "job": public_job(job) if job else None,
        },
        "saved": saved,
        "transcript": transcript,
        "project": (public_project(saved_project)
                    if saved_project else None),
        # Honest readiness: never "ready" while QA blockers remain.
        "message": (
            ("Built, but not ready to publish yet - fix the "
             "blockers in the Quality report, or ask Kodra to "
             "repair them. Preview it below."
             if (qa_report or {}).get("blockers") else
             "Your project is ready - preview it below, ask for "
             "changes, or download the HTML.")
            + ("" if saved else
               " Log in to save projects to your account.")),
        "credits": credits,
    }


def _require_login(request: Request):
    user = _session_user(request)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Log in to Kodra to see your saved projects.")
    return user


@app.get("/api/build/projects")
def build_projects(request: Request):
    from server.build_api import public_project
    user = _require_login(request)
    return {"projects": [public_project(r) for r in
                         _get_storage().project_list(user["id"])]}


@app.post("/api/build/projects")
def build_project_create(request: Request,
                         payload: Dict[str, Any] = Body(default={})):
    """New Project: a real persistent empty draft. No build credits
    are charged for creating it - only for building."""
    from server.build_api import (MAX_PROJECTS_PER_USER,
                                  new_empty_project, public_project)
    user = _require_login(request)
    if len(_get_storage().project_list(user["id"])) \
            >= MAX_PROJECTS_PER_USER:
        raise HTTPException(
            status_code=422,
            detail="Project limit reached - delete an old project "
                   "in My projects first.")
    record = new_empty_project(
        user["id"], str(payload.get("title") or ""),
        str(payload.get("project_type") or "auto"))
    # A saved prompt/description keeps it an ungenerated draft:
    # no generation, validation, scoring or credits on create.
    record["prompt"] = str(payload.get("prompt") or "")[:12000]
    record["description"] = str(
        payload.get("description") or "")[:300]
    if payload.get("template_id"):
        record["template_id"] = str(payload["template_id"])[:80]
    _get_storage().project_insert(record)
    return {"success": True, "project": public_project(record)}


def _deterministic_repair(record):
    """PR #103: mechanical defects (broken anchors, duplicate
    ids, unsafe innerHTML, alt/labels, dead nav buttons) are
    repaired free, with a version checkpoint, before any AI
    repair or publish block. Returns the fixes applied."""
    from server.auto_repair import auto_repair
    from server.build_api import blueprint_for
    from server.orchestrator import snapshot_project
    html = record.get("html") or ""
    if not html.strip():
        return []
    fixed, fixes = auto_repair(
        html, blueprint_for(record.get("prompt") or ""))
    if fixes and fixed != html:
        snapshot_project(record)
        record["html"] = fixed
        import time as _time
        record["updated_at"] = _time.time()
        _get_storage().project_update(record)
    return fixes


def _publish_readiness(record):
    """Specific, actionable publish blockers (PR #100). SkillNova
    root cause: the pre-PR90 build has an empty catalogue section
    and unsafe innerHTML, so the quality gate correctly blocks it;
    Repair & Validate fixes the existing project instead of
    forcing a full rebuild."""
    from server.build_api import validate_build_html
    blockers = []
    if record.get("archived"):
        blockers.append("This project is archived. Unarchive it, "
                        "then publish.")
    if not (record.get("html") or "").strip():
        blockers.append("Nothing built yet - describe what to "
                        "build in the workspace first.")
        return blockers
    blockers.extend(validate_build_html(record.get("html") or "",
                                        record.get("prompt") or ""))
    try:
        qa, _report, _backend = _project_qa(record)
        for b in qa.get("blockers") or []:
            if b not in blockers:
                blockers.append(b)
    except Exception:
        pass
    return blockers


@app.get("/api/build/projects/{project_id}")
def build_project(project_id: str, request: Request):
    from server.build_api import public_project
    user = _require_login(request)
    record = _get_storage().project_get(project_id)
    if not record or record.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Project not found.")
    project = public_project(record, include_html=True)
    if not (record.get("html") or "").strip():
        # PR #101 lifecycle root-cause fix: an ungenerated app is
        # Not started. Running QA on empty HTML produced the fake
        # 59/100 + 9 failed tests + Repair warning for new apps.
        project["backend"] = {"needed": False, "files": {}}
        project["qa"] = None
        return {"project": project}
    try:  # Phase 06 backend regenerated from the saved prompt
        from server.build_api import blueprint_for
        from server.backend_engine import generate_backend
        bp = blueprint_for(record.get("prompt") or "")
        project["backend"] = generate_backend(
            bp, record.get("title") or "My Kodra project",
            record.get("prompt") or "")
        from server.qa_engine import run_qa
        project["qa"] = run_qa(record.get("html") or "", bp,
                               project["backend"])
    except Exception:
        project["backend"] = {"needed": False, "files": {}}
        project["qa"] = None
    return {"project": project}


@app.delete("/api/build/projects/{project_id}")
def build_project_delete(project_id: str, request: Request):
    """Soft delete (trash): source + published site go offline,
    owner can Undo via restore-deleted. Owner-only."""
    import time as _time
    record = _owned_project(project_id, request)
    record["deleted_at"] = _time.time()
    record["published"] = False
    record["updated_at"] = _time.time()
    if not _get_storage().project_update(record):
        raise HTTPException(status_code=404, detail="Project not found.")
    return {"success": True, "recoverable": True,
            "message": "Project moved to trash. Its published "
                       "site is offline; Undo restores it."}


@app.post("/api/build/projects/{project_id}/restore-deleted")
def build_project_restore_deleted(project_id: str, request: Request):
    from server.build_api import public_project
    record = _owned_project(project_id, request, allow_deleted=True)
    record["deleted_at"] = None
    import time as _time
    record["updated_at"] = _time.time()
    _get_storage().project_update(record)
    return {"success": True, "project": public_project(record)}


def _owned_project(project_id: str, request: Request,
                   allow_deleted: bool = False):
    user = _require_login(request)
    record = _get_storage().project_get(project_id)
    if not record or record.get("user_id") != user["id"] or (
            record.get("deleted_at") and not allow_deleted):
        raise HTTPException(status_code=404, detail="Project not found.")
    return record


@app.get("/api/build/projects/{project_id}/publish-readiness")
def build_project_readiness(project_id: str, request: Request):
    from server.build_api import public_project
    record = _owned_project(project_id, request)
    generated = bool((record.get("html") or "").strip())
    blockers = _publish_readiness(record) if generated else []
    project = public_project(record)
    evidence = None
    if generated:
        try:
            evidence = _project_qa(record)[0].get("evidence")
        except Exception:
            evidence = None
    return {"ready": generated and not blockers,
            "evidence": evidence,
            "generated": generated,
            "lifecycle": project["status"],
            "can_publish": generated and not blockers,
            "can_repair": generated and bool(blockers),
            "blockers": blockers,
            "project": project,
            "proposed_slug": project["proposed_slug"],
            "public_path": project["public_path"]}


@app.post("/api/build/projects/{project_id}/repair")
def build_project_repair(project_id: str, request: Request,
                         authorization: str = Header(default=None),
                         x_api_key: str = Header(default=None)):
    """Repair & Validate: inspect the existing project, fix the
    verified blockers in place (version snapshot first, working
    features preserved), revalidate. Bounded: generate_build's
    own attempts. Costs the normal 5 build credits, refunded
    on failure; already-ready projects are not charged."""
    from agent.providers import ProviderError, build_provider
    from server.build_api import (BUILD_FAILURE_MESSAGES, BuildFailed,
                                  classify_provider_failure,
                                  generate_build, public_project)
    from server.orchestrator import snapshot_project
    from server.usage_meter import MeteringProvider
    record = _owned_project(project_id, request)
    if not (record.get("html") or "").strip():
        raise HTTPException(
            status_code=422,
            detail="This app has not been built yet - describe "
                   "what to build first. Nothing to repair.")
    # Deterministic repair first: same-build mechanical defects
    # are fixed free - no credits for Kodra's own generation bugs.
    fixes = _deterministic_repair(record)
    blockers = _publish_readiness(record)
    if not blockers:
        record["readiness_status"] = "ready"
        _get_storage().project_update(record)
        return {"success": True, "repaired": bool(fixes),
                "ready": True, "fixes": fixes,
                "blockers": [], "credits_charged": 0,
                "project": public_project(record, include_html=True)}
    if not (record.get("html") or "").strip():
        raise HTTPException(
            status_code=422,
            detail="Nothing to repair yet - build the project first.")
    meter_user, denied = _reserve_app_credits(
        request, authorization, x_api_key, "build")
    if denied is not None:
        return denied
    repair_prompt = (
        (record.get("prompt") or record.get("title") or "project")
        + "\n\nREPAIR & VALIDATE: fix exactly these verified "
          "problems in the existing project, preserve every "
          "working feature, render catalogue items as static "
          "HTML, use textContent/escapeHtml (never interpolated "
          "innerHTML): " + "; ".join(blockers[:8]))
    try:
        metered = MeteringProvider(build_provider())
        result = generate_build(metered, repair_prompt,
                                record.get("html"),
                                record.get("memory"))
    except (ProviderError, BuildFailed) as e:
        _settle_app_credits(meter_user, "build", 0.0, refund=True)
        kind = (e.kind if isinstance(e, BuildFailed)
                else classify_provider_failure(e))
        raise HTTPException(
            status_code=503 if kind in ("capacity", "timeout")
            else 502,
            detail=BUILD_FAILURE_MESSAGES.get(
                kind, BUILD_FAILURE_MESSAGES["invalid"]))
    credits = _settle_app_credits(meter_user, "build",
                                  metered.cost_usd)
    snapshot_project(record)
    record["html"] = result["html"]
    if not record.get("title_custom"):
        record["title"] = result["title"]
    import time as _time
    record["updated_at"] = _time.time()
    remaining = _publish_readiness(record)
    record["readiness_status"] = ("ready" if not remaining
                                  else "needs_repair")
    _get_storage().project_update(record)
    return {"success": True, "repaired": True,
            "ready": not remaining, "blockers": remaining,
            "credits_charged": 5, "credits": credits,
            "project": public_project(record, include_html=True)}


@app.post("/api/build/projects/{project_id}/publish")
def build_project_publish(project_id: str, request: Request,
                          payload: Dict[str, Any] = Body(default={})):
    """Owner-only publish to /p/<slug> (custom slug optional,
    unique). Specific blockers on failure - never a generic
    'rebuild it' - and the previous deployment stays live if an
    update is rejected."""
    from server.build_api import (publish_health, public_project,
                                  publish_project, valid_custom_slug)
    record = _owned_project(project_id, request)
    slug = str(payload.get("slug") or "").strip().lower()
    if slug:
        if not valid_custom_slug(slug):
            raise HTTPException(
                status_code=422,
                detail="URL slug must be 3-64 lowercase letters, "
                       "numbers or single hyphens.")
        owner = _get_storage().project_slug_owner(slug)
        if owner and owner != record.get("id"):
            raise HTTPException(
                status_code=409,
                detail="That URL is already taken - choose another.")
    if not (record.get("html") or "").strip():
        raise HTTPException(status_code=422, detail={
            "message": "Build this app first, then publish it.",
            "blockers": [], "lifecycle": "not_started"})
    fixes = _deterministic_repair(record)
    blockers = _publish_readiness(record) + publish_health(record)
    if blockers:
        record["readiness_status"] = "needs_repair"
        _get_storage().project_update(record)
        # Previous deployment (published_html snapshot) stays live.
        raise HTTPException(status_code=422, detail={
            "message": "Not ready to publish yet.",
            "blockers": blockers, "fixes_applied": fixes})
    previous = {k: record.get(k) for k in (
        "published", "public_slug", "published_html",
        "published_at", "published_version")}
    record = publish_project(record, slug or None)
    if not _get_storage().project_update(record):
        raise HTTPException(status_code=404, detail="Project not found.")
    # Health-verify the deployment actually resolves before
    # reporting success; roll back to the previous live version
    # if verification fails.
    live = _get_storage().project_get_by_slug(record["public_slug"])
    if not live or not live.get("published") or (
            live.get("published_html") or live.get("html")) != \
            record["published_html"]:
        record.update(previous)
        _get_storage().project_update(record)
        raise HTTPException(status_code=502, detail={
            "message": "Publishing could not be verified, so the "
                       "previous deployment was kept live.",
            "blockers": []})
    return {"success": True, "fixes_applied": fixes,
            "verified": True,
            "project": public_project(record)}


@app.post("/api/build/projects/{project_id}/unpublish")
def build_project_unpublish(project_id: str, request: Request):
    from server.build_api import public_project, unpublish_project
    record = unpublish_project(_owned_project(project_id, request))
    if not _get_storage().project_update(record):
        raise HTTPException(status_code=404, detail="Project not found.")
    return {"success": True, "project": public_project(record)}


def _owned_job(job_id: str, request: Request):
    user = _require_login(request)
    record = _get_storage().job_get(job_id)
    if not record or record.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Job not found.")
    return record


@app.get("/api/build/jobs")
def build_jobs(request: Request):
    from server.orchestrator import public_job
    user = _require_login(request)
    return {"jobs": [public_job(j) for j in
                     _get_storage().job_list(user["id"])]}


@app.get("/api/build/jobs/{job_id}")
def build_job(job_id: str, request: Request):
    from server.orchestrator import public_job
    return {"job": public_job(_owned_job(job_id, request))}


@app.post("/api/build/jobs/{job_id}/cancel")
def build_job_cancel(job_id: str, request: Request):
    """Owner-only cancel: marks the persistent job cancelled.
    Generation itself is one request, so this stops resumability
    bookkeeping, not an in-flight provider call."""
    from server.orchestrator import advance_job, public_job
    record = _owned_job(job_id, request)
    if record.get("status") in ("running", "planned"):
        advance_job(record, [], status="cancelled")
        _get_storage().job_update(record)
    return {"success": True, "job": public_job(record)}


@app.post("/api/build/jobs/{job_id}/resume")
def build_job_resume(job_id: str, request: Request):
    """Owner-only resume: returns the saved prompt + blueprint so
    the client can re-run with Allow (credits charge on the new
    run, never silently)."""
    from server.orchestrator import advance_job, public_job
    record = _owned_job(job_id, request)
    if record.get("status") not in ("failed", "cancelled", "planned"):
        raise HTTPException(
            status_code=409,
            detail="This job is not resumable.")
    advance_job(record, [], status="planned", error=None)
    _get_storage().job_update(record)
    return {"success": True, "job": public_job(record),
            "prompt": record.get("prompt") or ""}


@app.get("/api/build/projects/{project_id}/versions")
def build_project_versions(project_id: str, request: Request):
    from server.orchestrator import public_versions
    record = _owned_project(project_id, request)
    return {"versions": public_versions(record)}


@app.post("/api/build/projects/{project_id}/versions/{version_id}/restore")
def build_project_restore(project_id: str, version_id: str,
                          request: Request):
    from server.build_api import public_project
    from server.orchestrator import restore_version
    record = _owned_project(project_id, request)
    if restore_version(record, version_id) is None:
        raise HTTPException(status_code=404,
                            detail="Version not found.")
    if not _get_storage().project_update(record):
        raise HTTPException(status_code=404, detail="Project not found.")
    return {"success": True,
            "project": public_project(record, include_html=True)}



def _project_qa(record):
    """QA + completeness recheck for an edited/imported project."""
    from server.build_api import blueprint_for
    from server.backend_engine import generate_backend
    from server.orchestrator import completeness
    from server.qa_engine import run_qa
    bp = blueprint_for(record.get("prompt") or "")
    backend = generate_backend(bp, record.get("title") or "",
                               record.get("prompt") or "")
    return (run_qa(record.get("html") or "", bp, backend),
            completeness(record.get("html") or "", bp), backend)


@app.put("/api/build/projects/{project_id}")
def build_project_edit(project_id: str, request: Request,
                       payload: Dict[str, Any] = Body(default={})):
    """Owner code/visual editor save (Phase 08).

    Body: {"html": "..."} for the code editor, or
    {"title": "...", "brand_color": "#7c3aed"} for visual quick
    edit. The previous version is snapshotted before overwrite
    (Restore previous version undoes the edit). Secret-looking
    values and QA critical failures are rejected, nothing saved.
    """
    from server.build_api import public_project, title_from_html
    from server.deploy_engine import apply_visual_edit, validate_edit
    from server.orchestrator import snapshot_project
    record = _owned_project(project_id, request)
    if isinstance(payload.get("html"), str):
        doc = payload["html"]
    elif payload.get("title") or payload.get("brand_color"):
        doc = apply_visual_edit(record.get("html") or "",
                                payload.get("title"),
                                payload.get("brand_color"))
    else:
        raise HTTPException(status_code=422,
                            detail="Nothing to save.")
    problems = validate_edit(doc)
    if problems:
        raise HTTPException(status_code=422, detail=problems[0])
    candidate = dict(record, html=doc)
    qa, report, backend = _project_qa(candidate)
    critical = [f for f in qa.get("failures") or []
                if f.get("severity") == "critical"]
    if critical:
        raise HTTPException(
            status_code=422,
            detail="Not saved - critical problem: "
                   + critical[0].get("detail", "QA check failed"))
    snapshot_project(record)
    record["html"] = doc
    if payload.get("title"):
        record["title"] = str(payload["title"]).strip()[:120]
    else:
        record["title"] = title_from_html(
            doc, record.get("title") or "My Kodra project")
    import time as _time
    record["updated_at"] = _time.time()
    if not _get_storage().project_update(record):
        raise HTTPException(status_code=404, detail="Project not found.")
    project = public_project(record, include_html=True)
    project["qa"] = qa
    project["backend"] = backend
    return {"success": True, "project": project,
            "completeness": report}


@app.post("/api/build/projects/import")
def build_project_import(request: Request,
                         payload: Dict[str, Any] = Body(default={})):
    """Import a single .html file as a new project (Phase 08).

    The browser reads the file and sends its text; imported code
    is secret-scanned + QA-checked and only ever runs in the
    sandboxed preview, never on the server."""
    from server.build_api import (MAX_PROJECTS_PER_USER, new_project,
                                  public_project, title_from_html)
    from server.deploy_engine import validate_import
    user = _require_login(request)
    filename = str(payload.get("filename") or "")
    doc = payload.get("html")
    zip_entries = payload.get("zip_entries")
    if isinstance(zip_entries, list) and zip_entries:
        # ZIP import: contents are listed/validated in the browser
        # (central directory, traversal rejected there and here);
        # Kodra does not extract or execute archives. The project
        # records the file list so Build can recreate/continue it.
        entries = [str(e)[:200] for e in zip_entries[:200]]
        if any(e.startswith("/") or ".." in e.split("/")
               for e in entries):
            raise HTTPException(
                status_code=422,
                detail="That ZIP contains unsafe paths.")
        if len(_get_storage().project_list(user["id"])) \
                >= MAX_PROJECTS_PER_USER:
            raise HTTPException(
                status_code=422,
                detail="Project limit reached - delete an old "
                       "project in My projects first.")
        title = (filename.rsplit(".", 1)[0].replace("-", " ")
                 .replace("_", " ").strip().title()
                 or "Imported project")
        record = new_project(
            user["id"], title,
            "Imported ZIP project %s with files: %s. Recreate it "
            "as a working Kodra project." % (
                filename[:120], ", ".join(entries[:40])),
            "", project_type="import", title_custom=True)
        _get_storage().project_insert(record)
        return {"success": True,
                "project": public_project(record, include_html=True),
                "zip_entries": entries,
                "message": "ZIP listed (%d files), not extracted. "
                           "Describe it in Build to recreate it."
                           % len(entries)}
    if not isinstance(doc, str):
        raise HTTPException(status_code=422,
                            detail="Choose an .html file to import.")
    problems = validate_import(filename, doc)
    if problems:
        raise HTTPException(status_code=422, detail=problems[0])
    if len(_get_storage().project_list(user["id"])) \
            >= MAX_PROJECTS_PER_USER:
        raise HTTPException(
            status_code=422,
            detail="Project limit reached - delete an old project "
                   "in My projects first.")
    title = title_from_html(
        doc, filename.rsplit(".", 1)[0].replace("-", " ")
        .replace("_", " ").strip().title() or "Imported project")
    record = new_project(user["id"], title,
                         "Imported from " + filename[:120], doc)
    _get_storage().project_insert(record)
    project = public_project(record, include_html=True)
    qa, report, backend = _project_qa(record)
    project["qa"] = qa
    project["backend"] = backend
    return {"success": True, "project": project,
            "completeness": report}


@app.post("/api/build/projects/{project_id}/duplicate")
def build_project_duplicate(project_id: str, request: Request):
    from server.build_api import MAX_PROJECTS_PER_USER, public_project
    from server.deploy_engine import duplicate_record
    user = _require_login(request)
    record = _owned_project(project_id, request)
    if len(_get_storage().project_list(user["id"])) \
            >= MAX_PROJECTS_PER_USER:
        raise HTTPException(
            status_code=422,
            detail="Project limit reached - delete an old project "
                   "in My projects first.")
    copy_record = duplicate_record(record)
    _get_storage().project_insert(copy_record)
    return {"success": True, "project": public_project(copy_record)}


@app.post("/api/build/projects/{project_id}/rename")
def build_project_rename(project_id: str, request: Request,
                         payload: Dict[str, Any] = Body(default={})):
    from server.build_api import public_project
    from server.deploy_engine import rename_record
    record = _owned_project(project_id, request)
    if rename_record(record, str(payload.get("title") or "")) is None:
        raise HTTPException(status_code=422,
                            detail="Give the project a name.")
    record["title_custom"] = True  # renaming never changes slug/URL
    if not _get_storage().project_update(record):
        raise HTTPException(status_code=404, detail="Project not found.")
    return {"success": True, "project": public_project(record)}


@app.post("/api/build/projects/{project_id}/archive")
def build_project_archive(project_id: str, request: Request,
                          payload: Dict[str, Any] = Body(default={})):
    """Archive (takes the published site offline, slug kept) or
    unarchive with {"archived": false}."""
    from server.build_api import public_project
    from server.deploy_engine import set_archived
    record = _owned_project(project_id, request)
    set_archived(record, payload.get("archived", True) is not False)
    if not _get_storage().project_update(record):
        raise HTTPException(status_code=404, detail="Project not found.")
    return {"success": True, "project": public_project(record)}


@app.get("/p/{slug}")
def published_site(slug: str):
    """Public share link for a published Build project.

    Served with a sandbox CSP (opaque origin) so generated code
    cannot touch the Kodra session even on the same domain.
    """
    from server.build_api import PUBLIC_SITE_CSP, SLUG_RE
    record = (_get_storage().project_get_by_slug(slug)
              if SLUG_RE.match(slug or "") else None)
    if not record or not record.get("published"):
        # A published-site URL is opened in a browser/iframe: it
        # must render a page, never raw {"success":false,...}
        # JSON (PR #103 preview Not found).
        return HTMLResponse(
            status_code=404,
            content=("<!doctype html><html lang=\"en\"><head>"
                     "<meta charset=\"utf-8\"><meta name=\"viewport\" "
                     "content=\"width=device-width,initial-scale=1\">"
                     "<title>Site not found - Kodra</title></head>"
                     "<body style=\"font-family:sans-serif;"
                     "padding:3rem 1.5rem;text-align:center\">"
                     "<h1>This site is not published</h1><p>It may "
                     "have been unpublished or the link is wrong. "
                     "Open Kodra, go to My Apps, and publish it "
                     "again to get a working link.</p>"
                     "</body></html>"),
            headers={"X-Content-Type-Options": "nosniff",
                     "Cache-Control": "no-cache"})
    return HTMLResponse(
        # Live deployment snapshot; falls back to html for sites
        # published before snapshots existed.
        content=record.get("published_html") or record.get("html")
        or "",
        headers={
            "Content-Security-Policy": PUBLIC_SITE_CSP,
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-cache",
        })



@app.get("/api/github/repos")
def github_repos(request: Request,
                 authorization: Optional[str] = Header(default=None),
                 x_api_key: Optional[str] = Header(default=None)):
    denied = _require_paid_app_or_admin(request, authorization, x_api_key)
    if denied is not None:
        return denied
    """Repos the server GITHUB_TOKEN can access (dashboard dropdown).

    Requires KODRA_API_KEY like GitHub Fix itself; the GitHub token
    stays server-side and is never returned. 503 if it is not set."""
    from agent.github_fix import GitHubFixError
    from server.github_fix_api import GitHubTokenMissingError, list_repos

    try:
        return list_repos()
    except GitHubTokenMissingError as e:
        from server.friendly_errors import log_and_friendly
        raise HTTPException(status_code=503, detail=log_and_friendly(str(e)))
    except GitHubFixError as e:
        from server.friendly_errors import log_and_friendly
        raise HTTPException(status_code=502, detail=log_and_friendly(str(e)))


@app.get("/api/github/issues")
def github_issues(repo: str, request: Request,
                  authorization: Optional[str] = Header(default=None),
                  x_api_key: Optional[str] = Header(default=None)):
    denied = _require_paid_app_or_admin(request, authorization, x_api_key)
    if denied is not None:
        return denied
    """Open issues of ?repo=owner/name (dashboard dropdown, PRs
    excluded). Requires KODRA_API_KEY; 503 if GITHUB_TOKEN unset,
    422 for a malformed repo, 502 (redacted) on GitHub API failure."""
    from agent.github_fix import GitHubFixError
    from server.github_fix_api import GitHubTokenMissingError, list_issues

    try:
        return list_issues(repo)
    except GitHubTokenMissingError as e:
        from server.friendly_errors import log_and_friendly
        raise HTTPException(status_code=503, detail=log_and_friendly(str(e)))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except GitHubFixError as e:
        from server.friendly_errors import log_and_friendly
        raise HTTPException(status_code=502, detail=log_and_friendly(str(e)))


@app.post("/api/github/fix")
def github_fix_start(req: GitHubFixReq, request: Request,
                     authorization: Optional[str] = Header(default=None),
                     x_api_key: Optional[str] = Header(default=None)):
    denied = _require_paid_app_or_admin(request, authorization, x_api_key)
    if denied is not None:
        return denied
    """Dashboard GitHub Fix: start a background issue/task -> PR job.

    Requires KODRA_API_KEY like Agent Run mode (checked here and at the
    gateway). GITHUB_TOKEN is read from the server environment only.
    Returns 202-style job status; poll GET /api/github/fix/{job_id}.
    """
    from agent.github_fix import GitHubFixError
    from server.github_fix_api import (
        GitHubFixBusyError,
        GitHubTokenMissingError,
        start_job,
    )

    # Pricing safety: GitHub Fix = 10 credits under the hard spend
    # cap, reserved before the job starts; admin key bypasses.
    meter_user, denied = _reserve_app_credits(
        request, authorization, x_api_key, "github_fix")
    if denied is not None:
        return denied

    def metered_runner(repo, issue, task, dry_run, auto_merge, token, out):
        from agent.github_fix import run_fix_detailed
        from agent.providers import build_provider
        from server.usage_meter import MeteringProvider
        metered = MeteringProvider(build_provider())
        try:
            return run_fix_detailed(
                repo, issue=issue, task=task, dry_run=dry_run,
                auto_merge=auto_merge,
                token=token, provider=metered, out=out)
        finally:
            _settle_app_credits(meter_user, "github_fix",
                                metered.cost_usd)

    try:
        job = start_job(req.repo, issue=req.issue, task=req.task,
                        dry_run=req.dry_run, auto_merge=req.auto_merge,
                        runner=metered_runner if meter_user else None)
    except GitHubTokenMissingError as e:
        _settle_app_credits(meter_user, "github_fix", 0.0, refund=True)
        from server.friendly_errors import log_and_friendly
        raise HTTPException(status_code=503, detail=log_and_friendly(str(e)))
    except GitHubFixBusyError as e:
        _settle_app_credits(meter_user, "github_fix", 0.0, refund=True)
        from server.friendly_errors import BUSY
        raise HTTPException(status_code=409, detail=BUSY)
    except (ValueError, GitHubFixError) as e:
        _settle_app_credits(meter_user, "github_fix", 0.0, refund=True)
        raise HTTPException(status_code=422, detail=str(e))
    return JSONResponse(status_code=202, content=job)


@app.get("/api/github/fix/{job_id}")
def github_fix_status(job_id: str, request: Request,
                      authorization: Optional[str] = Header(default=None),
                      x_api_key: Optional[str] = Header(default=None)):
    denied = _require_paid_app_or_admin(request, authorization, x_api_key)
    if denied is not None:
        return denied
    """Poll a GitHub Fix job: queued/running/done/error, PR URL when
    done, changed files, redacted log/error."""
    from server.github_fix_api import get_job

    job = get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Unknown job id")
    return job

# --- Public API v1 (per-user keys; see API.md) ---
# Logic (auth/scopes/quota/rate/usage, OpenAI-shaped bodies) lives in
# server/public_api.py; these routes are thin wrappers. Storage is
# Postgres when DATABASE_URL is set (persistent; DATABASE.md), else
# hashed keys in KODRA_API_KEYS_FILE (ephemeral on Render free).
_api_key_store = None
_storage = None


def _storage_kind() -> str:
    from server.storage import storage_kind
    return storage_kind()


def _get_storage():
    global _storage
    if _storage is None:
        from server.storage import make_storage

        _storage = make_storage(
            keys_path=os.environ.get("KODRA_API_KEYS_FILE") or os.path.join(
                SYS_DIR, "api_keys.json"),
            claims_path=os.environ.get("KODRA_BILLING_FILE") or os.path.join(
                SYS_DIR, "billing_claims.json"),
            users_path=os.environ.get("KODRA_USERS_FILE") or os.path.join(
                SYS_DIR, "users.json"))
    return _storage


def _get_api_key_store():
    global _api_key_store
    if _api_key_store is None:
        from server.public_api import ApiKeyStore

        _api_key_store = ApiKeyStore(backend=_get_storage())
    return _api_key_store


_account_store = None


def _get_accounts():
    global _account_store
    if _account_store is None:
        from server.accounts import AccountStore

        _account_store = AccountStore(backend=_get_storage(),
                                      keys=_get_api_key_store())
    return _account_store


def _session_token(request: Request) -> Optional[str]:
    token = request.headers.get("x-session-token")
    if token:
        return token
    authorization = request.headers.get("authorization") or ""
    if authorization.lower().startswith("bearer kodra_sess_"):
        return authorization.split(None, 1)[1]
    return None


def _session_user(request: Request):
    try:
        return _get_accounts().authenticate(_session_token(request))
    except Exception:
        return None


def _require_paid_app_or_admin(request: Request, authorization, x_api_key):
    """Run/GitHub Fix gate: Isaac's admin KODRA_API_KEY always works;
    otherwise a logged-in account with a paid Kodra app subscription
    (app_plan pro/team). An API-plan purchase does not pass."""
    if RUNTIME.api_key and is_authorized(authorization, x_api_key,
                                         RUNTIME.api_key):
        return None
    if not RUNTIME.api_key:
        return None  # local dev, auth disabled (existing behavior)
    from server.accounts import require_paid_app
    from server.public_api import PublicApiError

    try:
        require_paid_app(_session_user(request))
    except PublicApiError as e:
        return _public_error(e)
    return None


def _is_admin(authorization, x_api_key) -> bool:
    return bool(RUNTIME.api_key and is_authorized(
        authorization, x_api_key, RUNTIME.api_key))


def _reserve_app_credits(request, authorization, x_api_key, action,
                         request_id=None):
    """(user, None) when credits were reserved for a logged-in user;
    (None, None) for admin/anonymous bypass; (None, response) when
    credits or the hard spend cap are exhausted."""
    if _is_admin(authorization, x_api_key):
        return None, None
    user = _session_user(request)
    if user is None:
        return None, None
    from server.public_api import PublicApiError
    try:
        _get_accounts().reserve_app_action(user, action,
                                           request_id=request_id)
    except PublicApiError as e:
        return None, _public_error(e)
    return user, None


def _settle_app_credits(user, action, cost_usd, refund=False,
                        request_id=None):
    if not user:
        return None
    return _get_accounts().settle_app_action(
        user["id"], action, cost_usd, refund_credits=refund,
        request_id=request_id)


def _public_error(e) -> JSONResponse:
    headers = {}
    if getattr(e, "retry_after", None):
        headers["Retry-After"] = str(e.retry_after)
    return JSONResponse(status_code=e.status, content=e.body(), headers=headers)


def _admin_denied(authorization, x_api_key) -> Optional[JSONResponse]:
    """Admin key management requires KODRA_API_KEY to be set AND match.
    Unlike require_api_key (no-op when unset for local dev), an unset
    admin key must never leave key creation open on a public URL."""
    from server.public_api import PublicApiError

    if not RUNTIME.api_key:
        return _public_error(PublicApiError(
            503, "admin_not_configured",
            "KODRA_API_KEY is not set on the server; admin key "
            "management is disabled until it is."))
    if not is_authorized(authorization, x_api_key, RUNTIME.api_key):
        return _public_error(PublicApiError(
            401, "invalid_admin_key",
            "Admin endpoints require KODRA_API_KEY as Bearer or X-API-Key."))
    return None


def _public_api_completer(messages, max_tokens, temperature):
    """kodra-1 completion. Default (KODRA_PUBLIC_API_MODE=agent): the
    hybrid agent in read-only Ask mode - KodraGPT first, Gemini fallback,
    tools can read the server workspace but never mutate. Mode=generate:
    direct KodraGPT SFT-format generation honoring max_tokens/temperature
    (small model, 256-token context - experimental)."""
    from server.agent_api import greeting_reply
    from server.public_api import PublicApiError

    last_user = next((m["content"] for m in reversed(messages)
                      if m["role"] == "user"), "")
    if len(messages) == 1:
        reply = greeting_reply(last_user)
        if reply is not None:
            return {"content": reply, "brain": "kodra", "provider_mode": "kodra"}

    if os.environ.get("KODRA_PUBLIC_API_MODE", "agent").strip().lower() == "generate":
        with state._state_lock:
            if state.training_running:
                raise PublicApiError(409, "training_running",
                                     "Kodra is busy right now. Try again in a minute.")
        if not state._generate_lock.acquire(blocking=False):
            raise PublicApiError(409, "generation_busy",
                                 "Kodra is busy right now. Try again in a minute.")
        try:
            if state.has_compatible_checkpoint() and not state.trained_checkpoint_loaded:
                state.trainer.load_checkpoint(LATEST_CKPT_PATH)
                state.trained_checkpoint_loaded = True
            instruction = "\n".join(
                f"{m['role']}: {m['content']}" for m in messages)[-1200:]
            prompt = f"### Instruction:\n{instruction}\n\n### Response:\n"
            full = state.generator.generate(
                prompt=prompt, max_new_tokens=max_tokens,
                temperature=max(temperature, 0.01), top_k=40)
        finally:
            state._generate_lock.release()
        decoded_prompt = state.tokenizer.decode(state.tokenizer.encode(prompt))
        text = full[len(decoded_prompt):] if full.startswith(decoded_prompt) else full
        text = text.split("<|endoftext|>")[0].split("### Instruction:")[0].strip()
        from server.usage_meter import estimate_tokens
        return {"content": text, "brain": "kodra",
                "provider_mode": "kodra",
                "metered_input_tokens": estimate_tokens(prompt),
                "metered_output_tokens": estimate_tokens(text)}

    from agent.providers import ProviderError, build_provider
    from server.agent_api import AgentBusyError, run_agent_task

    try:
        provider = build_provider()  # KODRA_AGENT_PROVIDER (hybrid in prod)
    except ProviderError as e:
        from server.friendly_errors import log_and_friendly
        raise PublicApiError(503, "not_available", log_and_friendly(str(e)))
    transcript = "\n".join(f"{m['role']}: {m['content']}" for m in messages)
    task = (
        "Answer the last user message as Kodra, a coding assistant. "
        "Conversation so far:\n" + transcript[-3500:]
    )
    from server.usage_meter import MeteringProvider
    metered = MeteringProvider(provider)
    workspace = os.path.abspath(os.path.join(SYS_DIR, ".."))
    try:
        result = run_agent_task(
            task, "ask", False, 4, metered, workspace,
            trained_checkpoint_loaded=state.trained_checkpoint_loaded)
    except AgentBusyError:
        from server.friendly_errors import BUSY
        raise PublicApiError(409, "busy", BUSY)
    content = (result.get("final_answer") or result.get("message") or "").strip()
    if result.get("status") != "completed" or not content:
        from server.friendly_errors import friendly_error
        raise PublicApiError(502, "could_not_complete",
                             friendly_error(content))
    return {"content": content, "brain": "kodra",
            "provider_mode": "kodra",
            "metered_input_tokens": metered.input_tokens,
            "metered_output_tokens": metered.output_tokens}


@app.post("/v1/chat/completions")
def v1_chat_completions(
    payload: Dict[str, Any] = Body(...),
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
):
    """OpenAI-compatible-ish chat. Auth: per-user kodra_live_ key."""
    from server.public_api import PublicApiError, chat_completion, extract_api_key

    try:
        return chat_completion(
            _get_api_key_store(), extract_api_key(authorization, x_api_key),
            payload, _public_api_completer)
    except PublicApiError as e:
        return _public_error(e)


@app.get("/v1/models")
def v1_models(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
):
    from server.public_api import PublicApiError, extract_api_key, models_body

    store = _get_api_key_store()
    try:
        record = store.authenticate(extract_api_key(authorization, x_api_key))
        store.require_scope(record, "models")
    except PublicApiError as e:
        return _public_error(e)
    return models_body()


@app.get("/v1/usage")
def v1_usage(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
):
    from server.public_api import PublicApiError, extract_api_key, usage_body

    store = _get_api_key_store()
    try:
        record = store.authenticate(extract_api_key(authorization, x_api_key))
        store.require_scope(record, "usage")
    except PublicApiError as e:
        return _public_error(e)
    return usage_body(store, record)


@app.post("/v1/admin/keys")
def v1_admin_create_key(
    payload: Dict[str, Any] = Body(default={}),
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
):
    """Create a per-user key. The plaintext is returned once, here only."""
    from server.public_api import PublicApiError

    denied = _admin_denied(authorization, x_api_key)
    if denied is not None:
        return denied
    try:
        record, plaintext = _get_api_key_store().create_key(
            name=str(payload.get("name") or ""),
            owner=str(payload.get("owner") or ""),
            plan=str(payload.get("plan") or "free"),
            scopes=payload.get("scopes"),
            monthly_quota=payload.get("monthly_quota"),
            rate_limit_per_minute=payload.get("rate_limit_per_minute"),
        )
    except PublicApiError as e:
        return _public_error(e)
    return JSONResponse(status_code=201, content={
        **record,
        "key": plaintext,
        "warning": "Copy this key now - it is shown once and stored only as a hash.",
    })


@app.get("/v1/admin/keys")
def v1_admin_list_keys(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
):
    denied = _admin_denied(authorization, x_api_key)
    if denied is not None:
        return denied
    return {"object": "list", "data": _get_api_key_store().list_keys()}


@app.delete("/v1/admin/keys/{key_id}")
def v1_admin_revoke_key(
    key_id: str,
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
):
    from server.public_api import PublicApiError

    denied = _admin_denied(authorization, x_api_key)
    if denied is not None:
        return denied
    try:
        return _get_api_key_store().revoke_key(key_id)
    except PublicApiError as e:
        return _public_error(e)



# --- User accounts (see server/accounts.py) ---
# app_plan = Kodra subscription (use Kodra); api_plan = Kodra API
# key/quota. Separate Paddle products, separate entitlements.
@app.post("/api/auth/signup")
def auth_signup(request: Request, payload: Dict[str, Any] = Body(default={})):
    from server.public_api import PublicApiError

    try:
        return _get_accounts().signup(payload.get("email"),
                                      payload.get("password"),
                                      ip=_client_ip(request))
    except PublicApiError as e:
        return _public_error(e)


@app.post("/api/auth/login")
def auth_login(request: Request, payload: Dict[str, Any] = Body(default={})):
    from server.public_api import PublicApiError

    try:
        return _get_accounts().login(payload.get("email"),
                                     payload.get("password"),
                                     ip=_client_ip(request))
    except PublicApiError as e:
        return _public_error(e)


@app.post("/api/auth/logout")
def auth_logout(request: Request):
    _get_accounts().logout(_session_token(request))
    return {"success": True}



@app.post("/api/auth/verify-email")
def auth_verify_email(payload: Dict[str, Any] = Body(default={})):
    from server.public_api import PublicApiError

    try:
        return _get_accounts().verify_email(payload.get("token"))
    except PublicApiError as e:
        return _public_error(e)


@app.post("/api/auth/resend-verification")
def auth_resend_verification(request: Request):
    from server.public_api import PublicApiError

    try:
        return _get_accounts().resend_verification(
            _session_user(request), ip=_client_ip(request))
    except PublicApiError as e:
        return _public_error(e)


@app.post("/api/auth/forgot-password")
def auth_forgot_password(request: Request,
                         payload: Dict[str, Any] = Body(default={})):
    from server.public_api import PublicApiError

    try:
        return _get_accounts().forgot_password(
            payload.get("email"), ip=_client_ip(request))
    except PublicApiError as e:
        return _public_error(e)


@app.post("/api/auth/reset-password")
def auth_reset_password(payload: Dict[str, Any] = Body(default={})):
    from server.public_api import PublicApiError

    try:
        return _get_accounts().reset_password(
            payload.get("token"), payload.get("password"))
    except PublicApiError as e:
        return _public_error(e)

@app.get("/api/auth/me")
def auth_me(request: Request):
    from server.public_api import PublicApiError

    user = _session_user(request)
    if user is None:
        return _public_error(PublicApiError(
            401, "login_required", "Log in to Kodra first."))
    accounts = _get_accounts()
    user = accounts.link_existing_keys(user)
    return {"user": accounts.public_user(user, include_keys=True)}



@app.get("/api/auth/preferences")
def auth_get_preferences(request: Request):
    from server.public_api import PublicApiError
    user = _session_user(request)
    if user is None:
        return _public_error(PublicApiError(401, "login_required", "Log in to Kodra first."))
    return {"preferences": _get_accounts().get_preferences(user)}


@app.put("/api/auth/preferences")
def auth_put_preferences(request: Request, payload: Dict[str, Any] = Body(default={})):
    from server.public_api import PublicApiError
    user = _session_user(request)
    if user is None:
        return _public_error(PublicApiError(401, "login_required", "Log in to Kodra first."))
    prefs = _get_accounts().update_preferences(user, (payload or {}).get("preferences", payload))
    return {"preferences": prefs}


@app.get("/api/auth/profile-picture")
def auth_get_profile_picture(request: Request):
    from server.public_api import PublicApiError
    user = _session_user(request)
    if user is None:
        return _public_error(PublicApiError(401, "login_required", "Log in to Kodra first."))
    return _get_accounts().get_profile_picture(user)


@app.put("/api/auth/profile-picture")
def auth_put_profile_picture(request: Request, payload: Dict[str, Any] = Body(default={})):
    from server.public_api import PublicApiError
    user = _session_user(request)
    if user is None:
        return _public_error(PublicApiError(401, "login_required", "Log in to Kodra first."))
    try:
        return _get_accounts().set_profile_picture(user, payload or {})
    except PublicApiError as e:
        return _public_error(e)


@app.delete("/api/auth/profile-picture")
def auth_delete_profile_picture(request: Request):
    from server.public_api import PublicApiError
    user = _session_user(request)
    if user is None:
        return _public_error(PublicApiError(401, "login_required", "Log in to Kodra first."))
    return _get_accounts().remove_profile_picture(user)


@app.get("/api/admin/overview")
def admin_overview(request: Request,
                   authorization: Optional[str] = Header(default=None),
                   x_api_key: Optional[str] = Header(default=None)):
    """Super Admin summary: real counts only, no fabricated revenue."""
    user = _session_user(request)
    from server.accounts import is_admin_user
    if not (user and is_admin_user(user)) and _admin_denied(authorization, x_api_key) is not None:
        return _admin_denied(authorization, x_api_key)
    storage = _get_storage()
    users = []
    try:
        users = storage.user_all()
    except Exception:
        users = []
    keys = _get_api_key_store().list_keys()
    from collections import Counter
    from server.release_readiness import release_summary
    jobs = []
    try:
        jobs = storage.job_list_all()
    except Exception:
        pass
    return {
        "users": {"total": len(users),
                  "app_plans": dict(Counter(u.get("app_plan") or "free" for u in users)),
                  "api_plans": dict(Counter(u.get("api_plan") or "free" for u in users))},
        "api_keys": {"total": len(keys),
                     "active": sum(1 for k in keys if not k.get("revoked_at"))},
        "build_jobs": {"total": len(jobs)},
        "release": release_summary(),
        "revenue": None,
        "revenue_note": "Revenue/invoices live in Paddle; not duplicated here.",
    }

@app.get("/api/auth/keys")
def auth_list_own_keys(request: Request):
    from server.public_api import PublicApiError

    user = _session_user(request)
    if user is None:
        return _public_error(PublicApiError(
            401, "login_required", "Log in to Kodra first."))
    accounts = _get_accounts()
    user = accounts.link_existing_keys(user)
    return {"object": "list", "data": accounts.api_keys_for(user)}


@app.post("/api/auth/keys")
def auth_create_own_key(request: Request,
                        payload: Dict[str, Any] = Body(default={})):
    from server.public_api import PublicApiError

    user = _session_user(request)
    project_id = payload.get("project_id") or None
    if project_id and user:
        proj = _get_storage().api_project_get(str(project_id))
        if not proj or proj.get("user_id") != user["id"]:
            raise HTTPException(status_code=404,
                                detail="API project not found.")
    try:
        record, plaintext = _get_accounts().create_own_api_key(
            user, payload.get("name"), project_id=project_id)
    except PublicApiError as e:
        return _public_error(e)
    if project_id:
        proj = _get_storage().api_project_get(str(project_id))
        if proj and record["id"] not in (proj.get("key_ids") or []):
            proj["key_ids"] = list(proj.get("key_ids") or []) + [record["id"]]
            _get_storage().api_project_update(proj)
    # Plaintext shown once, exactly like admin/billing issuance.
    return {"key": plaintext, "record": record}


@app.delete("/api/auth/keys/{key_id}")
def auth_revoke_own_key(key_id: str, request: Request):
    from server.public_api import PublicApiError

    user = _session_user(request)
    if user is None:
        return _public_error(PublicApiError(
            401, "login_required", "Log in to Kodra first."))
    try:
        return _get_api_key_store().revoke_own_key(
            key_id, user["id"], user["email"])
    except PublicApiError as e:
        return _public_error(e)


@app.post("/api/auth/keys/{key_id}/rotate")
def auth_rotate_own_key(key_id: str, request: Request):
    from server.public_api import PublicApiError
    user = _session_user(request)
    if user is None:
        return _public_error(PublicApiError(
            401, "login_required", "Log in to Kodra first."))
    try:
        record, plaintext = _get_api_key_store().rotate_own_key(
            key_id, user["id"], user["email"])
    except PublicApiError as e:
        return _public_error(e)
    return {"key": plaintext, "record": record}


@app.put("/api/auth/keys/{key_id}/project")
def auth_assign_key_project(key_id: str, request: Request,
                            payload: Dict[str, Any] = Body(default={})):
    """Assign a legacy/unassigned key to a project (or unassign with
    project_id null) without invalidating the key."""
    from server.public_api import PublicApiError
    user = _require_login(request)
    own = _own_keys_by_id(user)
    if key_id not in own:
        raise HTTPException(status_code=404, detail="API key not found.")
    project_id = payload.get("project_id") or None
    if project_id:
        _owned_api_project(str(project_id), request)
    store = _get_api_key_store()
    updated = store.update_key(key_id, project_id=project_id)
    # Keep project key_ids in sync both ways.
    for proj in _get_storage().api_project_list(user["id"]):
        ids = list(proj.get("key_ids") or [])
        want = proj["id"] == project_id
        if want and key_id not in ids:
            proj["key_ids"] = ids + [key_id]
            _get_storage().api_project_update(proj)
        elif not want and key_id in ids:
            proj["key_ids"] = [k for k in ids if k != key_id]
            _get_storage().api_project_update(proj)
    return {"success": True, "record": updated}


# --- API Projects (PR #101): developer integrations, separate
# from generated apps in My Apps. Existing keys are preserved and
# only ever shown masked (key_prefix); association is by key id.
def _public_api_project(record, keys_by_id, store):
    from server.public_api import public_record
    keys = []
    for kid in record.get("key_ids") or []:
        key = keys_by_id.get(kid)
        if not key:
            continue
        pub = public_record(key)
        usage = {}
        try:
            usage = store.month_usage(key)
        except Exception:
            usage = {}
        keys.append({
            "id": pub["id"], "name": pub["name"],
            "key_prefix": pub["key_prefix"], "plan": pub["plan"],
            "monthly_quota": pub["monthly_quota"],
            "monthly_token_cap": pub["monthly_token_cap"],
            "rate_limit_per_minute": pub["rate_limit_per_minute"],
            "requests_used": usage.get("requests", 0),
            "total_tokens": usage.get("total_tokens", 0),
            "revoked_at": pub["revoked_at"],
            "last_used_at": pub["last_used_at"]})
    last = max([k.get("last_used_at") or "" for k in keys], default="")
    return {"id": record.get("id"), "name": record.get("name"),
            "description": record.get("description") or "",
            "key_ids": list(record.get("key_ids") or []),
            "keys": keys, "key_count": len(keys),
            "requests_used": sum(k["requests_used"] for k in keys),
            "total_tokens": sum(k["total_tokens"] for k in keys),
            "last_activity": last or None,
            "created_at": record.get("created_at"),
            "updated_at": record.get("updated_at")}


def _owned_api_project(project_id, request):
    user = _require_login(request)
    record = _get_storage().api_project_get(project_id)
    if not record or record.get("user_id") != user["id"]:
        raise HTTPException(status_code=404,
                            detail="API project not found.")
    return user, record


def _own_keys_by_id(user):
    accounts = _get_accounts()
    user = accounts.link_existing_keys(user)
    raw = {k["id"]: k for k in _get_api_key_store().list_keys()}
    return {k["id"]: raw[k["id"]]
            for k in accounts.api_keys_for(user) if k["id"] in raw}


# -- Ask conversation history (PR #105) -------------------------------
# Chats used to live only in browser localStorage, so History showed
# nothing across devices/logout. These routes are the canonical
# server store; every one is owner-only (another user's id is a 404,
# never a leak). Creating/syncing a conversation charges no credits
# and creates no app or API project.

def _owned_conversation(conversation_id, request):
    user = _require_login(request)
    from server.chat_history import valid_conversation_id
    if not valid_conversation_id(conversation_id):
        raise HTTPException(status_code=404,
                            detail="Conversation not found.")
    record = _get_storage().conversation_get(conversation_id)
    if not record or record.get("user_id") != user["id"]:
        raise HTTPException(status_code=404,
                            detail="Conversation not found.")
    return user, record


@app.get("/api/conversations")
def conversations_list(request: Request, query: str = "",
                       archived: str = "", limit: int = 50,
                       offset: int = 0):
    user = _require_login(request)
    from server.chat_history import list_page
    archived_filter = (True if archived == "true"
                       else False if archived == "false" else None)
    return list_page(_get_storage().conversation_list(user["id"]),
                     query=query, archived=archived_filter,
                     limit=limit, offset=offset)


@app.post("/api/conversations/import")
def conversations_import(request: Request,
                         payload: Dict[str, Any] = Body(default={})):
    """Recover device-local chats after login. Idempotent by the
    client conversation id: re-importing never duplicates, and a
    newer server copy is never overwritten by an older local one."""
    user = _require_login(request)
    from server.chat_history import build_record, valid_conversation_id
    imported = skipped = 0
    for item in (payload.get("conversations") or [])[:100]:
        if not isinstance(item, dict) \
                or not valid_conversation_id(item.get("id")):
            skipped += 1
            continue
        existing = _get_storage().conversation_get(item["id"])
        if existing and existing.get("user_id") != user["id"]:
            skipped += 1
            continue
        record = build_record(user["id"], item["id"], item, existing)
        if record is None:
            skipped += 1
            continue
        if existing and (existing.get("updated_at") or 0) > \
                (record.get("updated_at") or 0):
            skipped += 1
            continue
        if _get_storage().conversation_upsert(record):
            imported += 1
        else:
            skipped += 1
    return {"success": True, "imported": imported, "skipped": skipped}


@app.get("/api/conversations/{conversation_id}")
def conversation_get(conversation_id: str, request: Request):
    _user, record = _owned_conversation(conversation_id, request)
    return {"conversation": record}


@app.put("/api/conversations/{conversation_id}")
def conversation_upsert(conversation_id: str, request: Request,
                        payload: Dict[str, Any] = Body(default={})):
    user = _require_login(request)
    from server.chat_history import build_record, summary, \
        valid_conversation_id
    if not valid_conversation_id(conversation_id):
        raise HTTPException(status_code=404,
                            detail="Conversation not found.")
    existing = _get_storage().conversation_get(conversation_id)
    if existing and existing.get("user_id") != user["id"]:
        raise HTTPException(status_code=404,
                            detail="Conversation not found.")
    record = build_record(user["id"], conversation_id, payload, existing)
    if record is None:
        # Empty draft (New Chat clicked, nothing sent): no row.
        return {"success": True, "stored": False}
    if not _get_storage().conversation_upsert(record):
        raise HTTPException(status_code=404,
                            detail="Conversation not found.")
    return {"success": True, "stored": True,
            "conversation": summary(record)}


@app.delete("/api/conversations/{conversation_id}")
def conversation_delete(conversation_id: str, request: Request):
    user, _record = _owned_conversation(conversation_id, request)
    _get_storage().conversation_delete(conversation_id, user["id"])
    return {"success": True}

@app.get("/api/developer/projects")
def api_projects_list(request: Request):
    user = _require_login(request)
    keys = _own_keys_by_id(user)
    store = _get_api_key_store()
    return {"projects": [_public_api_project(r, keys, store)
                         for r in _get_storage()
                         .api_project_list(user["id"])],
            "available_keys": [
                {"id": k["id"], "name": k.get("name"),
                 "key_prefix": k.get("key_prefix"),
                 "plan": k.get("plan"),
                 "revoked_at": k.get("revoked_at")}
                for k in keys.values()]}


@app.post("/api/developer/projects")
def api_project_create(request: Request,
                       payload: Dict[str, Any] = Body(default={})):
    import time as _t, uuid as _u
    user = _require_login(request)
    name = str(payload.get("name") or "").strip()[:120]
    if not name:
        raise HTTPException(status_code=422,
                            detail="Name the API project.")
    own = _own_keys_by_id(user)
    key_ids = [k for k in (payload.get("key_ids") or [])
               if k in own]
    # Idempotent create: a double-submit/retry with the same
    # idempotency_key returns the first project instead of a
    # duplicate (existing same-name projects are never auto-deleted).
    idem = str(payload.get("idempotency_key") or "")[:80]
    if idem:
        for existing in _get_storage().api_project_list(user["id"]):
            if existing.get("idempotency_key") == idem:
                return {"success": True, "deduplicated": True,
                        "project": _public_api_project(
                            existing, own, _get_api_key_store())}
    now = _t.time()
    record = {"id": _u.uuid4().hex, "user_id": user["id"],
              "name": name,
              "description": str(payload.get("description")
                                 or "")[:300],
              "key_ids": key_ids, "idempotency_key": idem or None,
              "created_at": now, "updated_at": now}
    _get_storage().api_project_insert(record)
    for kid in key_ids:
        _get_api_key_store().update_key(kid, project_id=record["id"])
    return {"success": True, "project": _public_api_project(
        record, own, _get_api_key_store())}


@app.put("/api/developer/projects/{project_id}")
def api_project_update(project_id: str, request: Request,
                       payload: Dict[str, Any] = Body(default={})):
    import time as _t
    user, record = _owned_api_project(project_id, request)
    if payload.get("name") is not None:
        name = str(payload["name"]).strip()[:120]
        if not name:
            raise HTTPException(status_code=422,
                                detail="Name the API project.")
        record["name"] = name
    if payload.get("description") is not None:
        record["description"] = str(payload["description"])[:300]
    own = _own_keys_by_id(user)
    if payload.get("key_ids") is not None:
        record["key_ids"] = [k for k in payload["key_ids"]
                             if k in own]
    record["updated_at"] = _t.time()
    _get_storage().api_project_update(record)
    return {"success": True, "project": _public_api_project(
        record, own, _get_api_key_store())}


@app.delete("/api/developer/projects/{project_id}")
def api_project_delete(project_id: str, request: Request):
    user, _record = _owned_api_project(project_id, request)
    # Deleting the project never revokes/deletes its API keys.
    _get_storage().api_project_delete(project_id, user["id"])
    return {"success": True,
            "message": "API project deleted. Its API keys were "
                       "not revoked; they become unassigned and keep "
                       "working. Historical usage is preserved."}


def _developer_entitlement(user):
    """Account entitlement from any active key, else the account's
    api_plan with zero usage (same PLANS source of truth)."""
    from server.public_api import PLANS
    store = _get_api_key_store()
    own = _own_keys_by_id(user)
    raw = list(own.values())
    if raw:
        # Raw records needed for usage; list_keys is public-shaped,
        # so rebuild from storage records via account_keys on a stub.
        stub = {"user_id": user["id"], "owner_email": user["email"],
                "plan": user.get("api_plan") or "free", "id": "stub"}
        return store.entitlement(stub), own
    plan = user.get("api_plan") or "free"
    limits = PLANS.get(plan, PLANS["free"])
    return {"plan": plan, "monthly_quota": limits["monthly_quota"],
            "monthly_token_cap": limits["monthly_token_cap"],
            "rate_limit_per_minute": limits["rate_limit_per_minute"],
            "usage": {"requests": 0, "prompt_tokens": 0,
                      "completion_tokens": 0, "total_tokens": 0},
            "requests_remaining": limits["monthly_quota"],
            "tokens_remaining": limits["monthly_token_cap"]}, own


def _own_logs(user):
    try:
        return _get_storage().api_log_list(user["id"], limit=1000)
    except Exception:
        return []


@app.get("/api/developer/overview")
def developer_overview(request: Request):
    from server.developer import overview_body
    user = _require_login(request)
    ent, own = _developer_entitlement(user)
    projects = _get_storage().api_project_list(user["id"])
    return overview_body(user=user, entitlement=ent, projects=projects,
                         keys=list(own.values()), logs=_own_logs(user))


@app.get("/api/developer/usage")
def developer_usage(request: Request):
    from server.developer import filter_logs
    user = _require_login(request)
    ent, own = _developer_entitlement(user)
    q = request.query_params
    def _num(name):
        try:
            return float(q[name]) if q.get(name) else None
        except ValueError:
            return None
    result = filter_logs(
        _own_logs(user), project_id=q.get("project_id") or None,
        key_id=q.get("key_id") or None, model=q.get("model") or None,
        status=q.get("status") or None,
        date_from=_num("date_from"), date_to=_num("date_to"),
        page=int(q.get("page") or 1),
        page_size=int(q.get("page_size") or 25))
    result["entitlement"] = ent
    result["keys"] = [{"id": k["id"], "name": k.get("name"),
                       "key_prefix": k.get("key_prefix")}
                      for k in own.values()]
    result["projects"] = [{"id": p["id"], "name": p.get("name")}
                          for p in _get_storage()
                          .api_project_list(user["id"])]
    return result


@app.get("/api/developer/models")
def developer_models(request: Request):
    from server.public_api import models_body
    _require_login(request)
    return models_body()


@app.get("/api/developer/projects/{project_id}")
def api_project_detail(project_id: str, request: Request):
    from server.developer import filter_logs
    user, record = _owned_api_project(project_id, request)
    own = _own_keys_by_id(user)
    logs = [l for l in _own_logs(user)
            if l.get("project_id") == project_id
            or l.get("key_id") in (record.get("key_ids") or [])]
    return {"project": _public_api_project(
                record, own, _get_api_key_store()),
            "usage": filter_logs(logs, page=1, page_size=25),
            "available_keys": [
                {"id": k["id"], "name": k.get("name"),
                 "key_prefix": k.get("key_prefix"),
                 "project_id": k.get("project_id"),
                 "revoked_at": k.get("revoked_at")}
                for k in own.values()]}


# --- Gallery remix (PR #101): independent draft from a template
# prompt; the gallery original is never modified, no credits until
# the user builds in the workspace.
@app.post("/api/build/gallery/remix")
def gallery_remix(request: Request,
                  payload: Dict[str, Any] = Body(default={})):
    from server.build_api import (MAX_PROJECTS_PER_USER,
                                  new_empty_project, public_project)
    user = _require_login(request)
    prompt = str(payload.get("prompt") or "").strip()[:12000]
    if not prompt:
        raise HTTPException(status_code=422,
                            detail="Remix needs the template prompt.")
    if len(_get_storage().project_list(user["id"])) \
            >= MAX_PROJECTS_PER_USER:
        raise HTTPException(status_code=422,
                            detail="App limit reached - delete an "
                                   "old app in My Apps first.")
    title = str(payload.get("title") or "").strip()[:120] \
        or "Remix"
    record = new_empty_project(user["id"], title, "auto")
    customize = str(payload.get("customization") or "").strip()
    record["prompt"] = prompt + (
        "\n\nCustomization: " + customize if customize else "")
    record["description"] = str(
        payload.get("description") or "")[:300]
    record["template_id"] = str(payload.get("template_id")
                                or "")[:80]
    _get_storage().project_insert(record)
    return {"success": True, "project": public_project(record)}


# --- Paddle billing (see BILLING.md) ---
# Checkout/claim are public by design: the claim_id is a random secret
# and the webhook is authenticated by Paddle's HMAC signature over the
# raw body (gateway forwards exact bytes + Paddle-Signature header).
_claim_store = None
_checkout_limiter = None


def _get_billing():
    global _claim_store, _checkout_limiter
    from server.billing import (CheckoutRateLimiter, ClaimStore,
                                billing_config)

    if _claim_store is None:
        _claim_store = ClaimStore(backend=_get_storage())
        _checkout_limiter = CheckoutRateLimiter()
    return billing_config(), _claim_store, _checkout_limiter


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for") or ""
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@app.get("/api/billing/config")
def billing_config_route():
    from server.billing import config_body

    config, _, _ = _get_billing()
    return config_body(config, storage=_storage_kind())


@app.post("/api/billing/checkout-session")
def billing_checkout_session(request: Request,
                             payload: Dict[str, Any] = Body(default={})):
    from server.billing import create_checkout_session
    from server.public_api import PublicApiError

    config, claims, limiter = _get_billing()
    try:
        return create_checkout_session(config, claims, limiter,
                                       _client_ip(request), payload,
                                       user=_session_user(request))
    except PublicApiError as e:
        return _public_error(e)


@app.get("/api/billing/claim/{claim_id}")
def billing_claim(claim_id: str):
    from server.public_api import PublicApiError

    _, claims, _ = _get_billing()
    try:
        return claims.claim_once(claim_id)
    except PublicApiError as e:
        return _public_error(e)


@app.post("/api/billing/paddle/webhook")
async def billing_paddle_webhook(request: Request):
    from server.billing import handle_webhook
    from server.public_api import PublicApiError

    config, claims, _ = _get_billing()
    raw_body = await request.body()
    try:
        result = handle_webhook(
            config, _get_api_key_store(), claims, raw_body,
            request.headers.get("paddle-signature"),
            accounts=_get_accounts())
    except PublicApiError as e:
        return _public_error(e)
    logger.info("paddle webhook: %s", result)
    return result


@app.get("/api/model-info")
def get_model_info():
    return {
        "success": True,
        "name": "Kodra AI Agent",
        "architecture": "Causal Transformer GPT",
        "param_count": state.model.count_parameters(),
        "vocab_size": state.tokenizer.vocab_size,
        "context_length": state.config.model.context_length,
        "embedding_dim": state.config.model.embedding_dim,
        "heads": state.config.model.attention_heads,
        "layers": state.config.model.transformer_layers,
        "model_size": RUNTIME.model_size,
        "trained_checkpoint_loaded": state.trained_checkpoint_loaded,
    }


@app.post("/api/tokenize", dependencies=[Depends(require_api_key)])
def tokenize(req: TokenizeReq):
    tokens = state.tokenizer.encode(req.text)
    token_chars = [c for c in req.text]
    return {
        "success": True,
        "text": req.text,
        "tokens": tokens,
        "token_chars": token_chars,
        "vocab_size": state.tokenizer.vocab_size,
    }


@app.post("/api/generate", dependencies=[Depends(require_api_key)])
def generate(req: GenerateReq):
    with state._state_lock:
        training = state.training_running
    if training:
        # Generating mid-training would read weights while the training
        # thread mutates them; refuse instead of returning garbage.
        return JSONResponse(
            status_code=409,
            content={"success": False, "error": "Training is running; generation is unavailable until it stops"},
        )
    if not state._generate_lock.acquire(blocking=False):
        return JSONResponse(
            status_code=409,
            content={"success": False, "error": "A generation is already running; try again in a few seconds"},
        )
    try:
        has_ckpt = state.has_compatible_checkpoint()
        if has_ckpt and not state.trained_checkpoint_loaded:
            state.trainer.load_checkpoint(LATEST_CKPT_PATH)
            state.trained_checkpoint_loaded = True
        t0 = time.time()
        generated = state.generator.generate(
            prompt=req.prompt,
            max_new_tokens=req.max_new_tokens,
            temperature=req.temperature,
            top_k=req.top_k,
        )
        t1 = time.time()
    finally:
        state._generate_lock.release()

    # Slice by the *decoded* prompt, not the raw prompt: characters outside
    # the tokenizer vocab are dropped on decode, so len(req.prompt) would
    # cut into the generated text.
    decoded_prompt = state.tokenizer.decode(state.tokenizer.encode(req.prompt))
    generated_text = (
        generated[len(decoded_prompt):]
        if generated.startswith(decoded_prompt)
        else generated
    )
    return {
        "success": True,
        "prompt": req.prompt,
        "generated_text": generated_text,
        "full_output": generated,
        # The generator runs exactly max_new_tokens sampling steps.
        "tokens_generated": req.max_new_tokens,
        "time_taken_sec": round(t1 - t0, 3),
        "used_trained_checkpoint": state.trained_checkpoint_loaded,
        "note": None if state.trained_checkpoint_loaded else (
            "No trained checkpoint available - output reflects a randomly "
            "initialized model, not a trained one."
        ),
    }


@app.get("/api/train/metrics")
def train_metrics():
    recent = state.trainer.history[-50:]
    return {
        "success": True,
        "training_running": state.training_running,
        "current_epoch": state.current_epoch,
        "step_count": state.trainer.step_count,
        "tokens_processed": state.trainer.tokens_processed,
        "best_val_loss": state.trainer.best_val_loss if state.trainer.best_val_loss != float("inf") else None,
        "nan_events": state.trainer.nan_events,
        "checkpoint_available": state.has_compatible_checkpoint(),
        "history": recent,
    }


@app.post("/api/train/start", dependencies=[Depends(require_api_key)])
def start_training():
    def run_loop():
        try:
            epoch = 1
            max_epochs = state.config.training.max_epochs
            total_steps = max_epochs * max(1, len(state.train_loader))
            while epoch <= max_epochs:
                with state._state_lock:
                    if not state.training_running:
                        break
                    state.current_epoch = epoch
                state.trainer.train_epoch(epoch, total_steps=total_steps)
                state.trainer.save_latest_and_best(CHECKPOINT_DIR)
                state.trained_checkpoint_loaded = True
                epoch += 1
        finally:
            with state._state_lock:
                state.training_running = False

    # Atomically claim the running state before spawning the thread, so two
    # concurrent start requests can never launch two training loops.
    with state._state_lock:
        if state.training_running:
            return {"success": True, "message": "Training is already running"}
        state.training_running = True
        state.training_thread = threading.Thread(target=run_loop, daemon=True)
        thread = state.training_thread
    try:
        thread.start()
    except Exception:
        with state._state_lock:
            state.training_running = False
        raise
    return {"success": True, "message": "Training started"}


@app.post("/api/train/stop", dependencies=[Depends(require_api_key)])
def stop_training():
    with state._state_lock:
        was_running = state.training_running
        state.training_running = False
    # Flag-based stop: the training thread checks between epochs, so the
    # current epoch finishes before it exits.
    message = (
        "Training stop requested; the current epoch will finish before the training thread exits"
        if was_running
        else "Training is not running"
    )
    return {"success": True, "message": message}


@app.post("/api/train/reset", dependencies=[Depends(require_api_key)])
def reset_training():
    with state._state_lock:
        if state.training_running:
            # Resetting counters under a live training thread corrupts its
            # state; the caller must stop training first.
            return JSONResponse(
                status_code=409,
                content={"success": False, "error": "Training is running; stop it before resetting"},
            )
        state.trainer.step_count = 0
        state.trainer.tokens_processed = 0
        state.trainer.history = []
        state.current_epoch = 0
    return {"success": True, "message": "Training state reset"}


_PYTEST_LINE_RE = re.compile(r"^(\S+::\S+)\s+(PASSED|FAILED|ERROR|SKIPPED)")


@app.post("/api/tests/run", dependencies=[Depends(require_api_key)])
def run_tests():
    """Executes the real pytest suite as a subprocess and parses its actual
    output. Never returns fabricated pass/fail results."""
    t0 = time.time()
    try:
        res = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/", "-v", "--tb=short"],
            capture_output=True,
            text=True,
            cwd=SYS_DIR,
            timeout=600,
        )
    except subprocess.TimeoutExpired:
        return {"success": False, "error": "Test run timed out after 600s"}

    stdout = res.stdout or ""
    results: List[Dict[str, Any]] = []
    for line in stdout.splitlines():
        m = _PYTEST_LINE_RE.match(line.strip())
        if m:
            results.append({"name": m.group(1), "status": m.group(2), "duration_ms": None})

    passed = sum(1 for r in results if r["status"] == "PASSED")
    failed = sum(1 for r in results if r["status"] in ("FAILED", "ERROR"))
    skipped = sum(1 for r in results if r["status"] == "SKIPPED")

    report = {
        "success": res.returncode == 0,
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "total": len(results),
        "duration_sec": round(time.time() - t0, 2),
        "results": results,
        "raw_output_tail": stdout[-4000:],
    }
    state.last_test_run = report
    return report
