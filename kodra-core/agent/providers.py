"""
Model providers for the Kodra Agent loop.

The loop talks to a pluggable provider, selected by
KODRA_AGENT_PROVIDER=gemini|kodra|hybrid (default gemini, for safety):

  - GeminiProvider: external brain via Google's Gemini REST API
    (stdlib urllib only - no new dependencies).
  - KodraLocalProvider: the loaded KodraGPT checkpoint itself, prompted
    in the exact tool-trajectory format it was fine-tuned on
    (datasets/tool_dataset.py). EXPERIMENTAL: context is 256 tokens and
    the model is ~5.85M params, so it can only handle tiny tasks; strict
    JSON validation rejects anything that is not one planner step.
  - HybridProvider: try KodraGPT first, fall back to Gemini on any
    local failure (invalid JSON, no checkpoint, context overflow).
  - ScriptedProvider: canned responses for tests/demos, no network.

A provider only turns (system prompt + conversation) into raw model text.
Parsing that text into tool requests is agent/planner.py's job; deciding
whether a tool may run is agent/permissions.py's job.
"""
import json
import os
import re
import urllib.error
import urllib.request
import threading
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, List, Optional, Union

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
_GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class ProviderError(RuntimeError):
    """Raised when a provider cannot produce a completion. Messages must
    never contain API keys or full upstream response bodies."""


class _EmptyGeminiResponse(ProviderError):
    """HTTP 200 but no usable candidate text (retryable unless blocked)."""

    def __init__(self, message: str, retryable: bool = True):
        super().__init__(message)
        self.retryable = retryable


PROVIDER_MODES = ("gemini", "kodra", "hybrid")
DEFAULT_PROVIDER_MODE = "gemini"


def resolve_provider_mode(name: Optional[str] = None) -> str:
    """KODRA_AGENT_PROVIDER selection; default gemini (safe: KodraGPT
    tool-calling is experimental and context-limited)."""
    mode = (name or os.environ.get("KODRA_AGENT_PROVIDER")
            or DEFAULT_PROVIDER_MODE).strip().lower()
    if mode not in PROVIDER_MODES:
        raise ProviderError(
            f"Unknown KODRA_AGENT_PROVIDER {mode!r}. "
            f"Available: {', '.join(PROVIDER_MODES)}.")
    return mode


# Process-wide "which brain answered last" for status endpoints.
_last_brain_lock = threading.Lock()
_last_brain: Optional[str] = None


def _record_brain(brain: str) -> None:
    global _last_brain
    with _last_brain_lock:
        _last_brain = brain


def last_brain_used() -> Optional[str]:
    with _last_brain_lock:
        return _last_brain


class ModelProvider(ABC):
    """Interface every agent-loop model provider implements."""

    name: str = "provider"
    # True when completions come from an external model (not KodraGPT).
    # PermissionPolicy uses this: autonomous mutation is allowed only with
    # a trained checkpoint OR an external provider (plus approval gates).
    is_external: bool = False
    # Brain that produced the most recent completion ("gemini"/"kodra").
    last_brain: Optional[str] = None
    # True when a trained KodraGPT checkpoint backs this provider.
    trained_checkpoint_loaded: Union[bool, Callable[[], bool]] = False

    @property
    def provider_mode(self) -> str:
        return self.name

    def has_trained_checkpoint(self) -> bool:
        value = self.trained_checkpoint_loaded
        return bool(value() if callable(value) else value)

    @abstractmethod
    def complete(self, system_prompt: str, messages: List[Dict[str, str]]) -> str:
        """messages: [{"role": "user"|"assistant", "content": str}, ...].
        Returns the model's raw text reply."""


class GeminiProvider(ModelProvider):
    name = "gemini"
    is_external = True

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None, timeout: Optional[float] = None):
        self.api_key = api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")
        self.model = model or os.environ.get("KODRA_AGENT_MODEL") or DEFAULT_GEMINI_MODEL
        self.timeout = timeout if timeout is not None else float(os.environ.get("KODRA_AGENT_TIMEOUT", "180"))
        if not self.api_key:
            raise ProviderError(
                "GEMINI_API_KEY is not set. The Kodra Agent loop needs an "
                "external model provider until KodraGPT is instruction-tuned: "
                "set GEMINI_API_KEY in your environment or in the repo-root "
                ".env file (see .env.example), then retry."
            )

    # Agent steps are one JSON object, but thinking tokens count against
    # maxOutputTokens on Gemini 3 models. 8192 leaves room for both; a
    # small cap is a known cause of HTTP 200 + empty text + MAX_TOKENS.
    _MAX_OUTPUT_TOKENS = 8192
    _MAX_CONTEXT_CHARS = 60000
    _MAX_MESSAGE_CHARS = 12000

    @classmethod
    def _trim_messages(cls, messages: List[Dict[str, str]],
                       budget: Optional[int] = None) -> List[Dict[str, str]]:
        """Bound total context: keep the task (first message) and the most
        recent observations, truncating long messages and dropping the
        middle of long histories instead of sending an ever-growing prompt."""
        budget = budget or cls._MAX_CONTEXT_CHARS
        trimmed = []
        for msg in messages:
            content = str(msg.get("content", ""))
            if len(content) > cls._MAX_MESSAGE_CHARS:
                keep = cls._MAX_MESSAGE_CHARS // 2
                content = (content[:keep]
                           + f"\n... [truncated {len(content) - cls._MAX_MESSAGE_CHARS} chars] ...\n"
                           + content[-keep:])
            trimmed.append({"role": msg.get("role", "user"), "content": content})
        total = sum(len(m["content"]) for m in trimmed)
        while total > budget and len(trimmed) > 2:
            dropped = trimmed.pop(1)  # oldest after the task message
            total -= len(dropped["content"])
        if total > budget and trimmed:
            # Still too big (e.g. one huge task): shrink the last message.
            excess = total - budget
            last = trimmed[-1]["content"]
            trimmed[-1]["content"] = last[:max(0, len(last) - excess)]
        return trimmed

    def _thinking_config(self, low: bool) -> Optional[Dict[str, Any]]:
        if not low:
            return None
        model = self.model.lower()
        if model.startswith("gemini-3"):
            # Gemini 3 uses thinkingLevel; numeric thinkingBudget is the
            # 2.5-era field and can be rejected / misrouted on 3.x.
            return {"thinkingLevel": "low"}
        if model.startswith("gemini-2.5-flash"):
            return {"thinkingBudget": 0}
        return None

    def _build_request(self, system_prompt: str, messages: List[Dict[str, str]],
                       low_thinking: bool = False,
                       context_budget: Optional[int] = None) -> urllib.request.Request:
        contents = []
        for msg in self._trim_messages(messages, context_budget):
            role = "model" if msg.get("role") == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": msg.get("content", "")}]})
        generation_config: Dict[str, Any] = {
            "temperature": 0.2,
            "maxOutputTokens": self._MAX_OUTPUT_TOKENS,
        }
        thinking = self._thinking_config(low_thinking)
        if thinking:
            generation_config["thinkingConfig"] = thinking
        body = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": generation_config,
        }
        return urllib.request.Request(
            _GEMINI_ENDPOINT.format(model=self.model),
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": self.api_key},
            method="POST",
        )

    @staticmethod
    def _response_detail(payload: Dict[str, Any]) -> str:
        """Safe diagnostic fields only: finish/block reasons + token counts,
        never candidate text or the full body."""
        bits = []
        feedback = payload.get("promptFeedback") or {}
        if isinstance(feedback, dict) and feedback.get("blockReason"):
            bits.append(f"blockReason={feedback['blockReason']}")
        candidates = payload.get("candidates") or []
        if candidates and isinstance(candidates[0], dict):
            candidate = candidates[0]
            if candidate.get("finishReason"):
                bits.append(f"finishReason={candidate['finishReason']}")
            if candidate.get("finishMessage"):
                bits.append(str(candidate["finishMessage"])[:200])
            ratings = candidate.get("safetyRatings") or []
            flagged = [f"{r.get('category')}={r.get('probability')}"
                       for r in ratings if isinstance(r, dict)
                       and str(r.get("probability", "")).upper() in ("MEDIUM", "HIGH")]
            if flagged:
                bits.append("safety: " + ", ".join(flagged[:4]))
        usage = payload.get("usageMetadata") or {}
        if isinstance(usage, dict):
            for key in ("thoughtsTokenCount", "candidatesTokenCount", "promptTokenCount"):
                if usage.get(key) is not None:
                    bits.append(f"{key}={usage[key]}")
        return "; ".join(bits)


    @staticmethod
    def _extract_malformed_call(payload: Dict[str, Any]) -> Optional[str]:
        """Gemini sometimes returns finishReason=MALFORMED_FUNCTION_CALL
        with the intended planner JSON embedded in finishMessage as
        ``call:{...}``. Recover it when it is a valid planner step."""
        candidates = payload.get("candidates") or []
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            texts = [str(candidate.get("finishMessage") or "")]
            parts = ((candidate.get("content") or {}).get("parts") or [])
            texts += [str(part.get("text", "")) for part in parts
                      if isinstance(part, dict)]
            for text in texts:
                for match in re.finditer(r"call:\s*(\{)", text):
                    try:
                        obj, _ = json.JSONDecoder().raw_decode(
                            text[match.start(1):])
                    except ValueError:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    if isinstance(obj.get("final"), str) and obj["final"].strip():
                        return json.dumps({"final": obj["final"]})
                    tool = obj.get("tool")
                    args = obj.get("args", {})
                    if isinstance(tool, str) and tool and isinstance(args, dict):
                        rationale = obj.get("rationale", "")
                        return json.dumps({
                            "tool": tool, "args": args,
                            "rationale": rationale if isinstance(rationale, str) else "",
                        })
        return None

    @classmethod
    def _parse_response(cls, payload: Dict[str, Any]) -> str:
        if not isinstance(payload, dict):
            raise _EmptyGeminiResponse("Gemini returned a malformed response (not an object).")
        detail = cls._response_detail(payload)
        suffix = f" ({detail})" if detail else ""
        feedback = payload.get("promptFeedback") or {}
        block_reason = feedback.get("blockReason") if isinstance(feedback, dict) else None
        candidates = payload.get("candidates") or []
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            parts = ((candidate.get("content") or {}).get("parts") or [])
            # Skip thought-summary parts; only visible text drives the loop.
            text = "".join(str(part.get("text", "")) for part in parts
                           if isinstance(part, dict) and not part.get("thought"))
            if not text.strip():
                continue
            if candidate.get("finishReason") == "MAX_TOKENS":
                # Partial JSON would just fail planner parsing; retry concise.
                raise _EmptyGeminiResponse(
                    f"Gemini response was truncated before completing{suffix}.")
            return text
        recovered = cls._extract_malformed_call(payload)
        if recovered:
            return recovered
        finish = ""
        if candidates and isinstance(candidates[0], dict):
            finish = str(candidates[0].get("finishReason") or "")
        blocked = bool(block_reason) or finish in (
            "SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION")
        raise _EmptyGeminiResponse(
            f"Gemini returned an empty response{suffix}.", retryable=not blocked)

    def _complete_once(self, system_prompt: str, messages: List[Dict[str, str]],
                       low_thinking: bool = False,
                       context_budget: Optional[int] = None) -> str:
        request = self._build_request(system_prompt, messages,
                                      low_thinking=low_thinking,
                                      context_budget=context_budget)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as e:
            # Include Google's error message (it names the fix, e.g. a
            # retired model) but never the key or full body.
            detail = ""
            try:
                payload = json.loads(e.read().decode("utf-8"))
                detail = str(payload.get("error", {}).get("message", ""))[:300]
            except Exception:
                detail = ""
            if self.api_key and self.api_key in detail:
                detail = detail.replace(self.api_key, "[redacted]")
            suffix = f" {detail}" if detail else ""
            raise ProviderError(
                f"Gemini API request failed: HTTP {e.code} {e.reason} "
                f"(model={self.model}).{suffix}"
            )
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ProviderError(f"Gemini API request failed: {e.__class__.__name__}: {e}.")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise _EmptyGeminiResponse("Gemini returned a non-JSON response.")
        return self._parse_response(payload)

    def complete(self, system_prompt: str, messages: List[Dict[str, str]]) -> str:
        """Retry empty/truncated 200s (thinking ate the budget, transient
        empty candidate) up to 2 times: first with low thinking and a
        concise-step reminder, then with a much smaller context. Blocked
        (safety) responses and HTTP errors surface immediately."""
        attempts = [
            (messages, False, None),
            (messages + [{"role": "user", "content":
                          "Your previous reply was empty. Reply now with exactly "
                          "one short JSON step object and nothing else."}],
             True, self._MAX_CONTEXT_CHARS // 2),
            (messages + [{"role": "user", "content":
                          "Reply with exactly one short JSON step object: "
                          '{\"tool\": \"<name>\", \"args\": {...}} or '
                          '{\"final\": \"<answer>\"}. No prose.'}],
             True, self._MAX_CONTEXT_CHARS // 4),
        ]
        last_error: Optional[_EmptyGeminiResponse] = None
        for attempt_messages, low_thinking, budget in attempts:
            try:
                text = self._complete_once(system_prompt, attempt_messages,
                                           low_thinking=low_thinking,
                                           context_budget=budget)
                self.last_brain = "gemini"
                _record_brain("gemini")
                return text
            except _EmptyGeminiResponse as e:
                last_error = e
                if not e.retryable:
                    raise ProviderError(str(e)) from None
        raise ProviderError(
            f"{last_error} Retried twice with low thinking and reduced "
            "context; try a narrower task.") from None

class KodraLocalError(ProviderError):
    """Local KodraGPT could not produce a valid planner step. In hybrid
    mode this triggers Gemini fallback; in kodra-only mode it surfaces."""


def format_tool_prompt(messages: List[Dict[str, str]],
                       read_only: bool = False) -> str:
    """Render runtime messages in the tool_dataset trajectory format.

    The runtime's first user message is "Task: ...\\n\\nWorkspace
    top-level entries:\\n..."; later user messages are Observations
    (with a trailing "Reply with the next JSON step object." the
    training data never had). The system prompt is NOT included: at
    256 tokens it would not fit, and the fine-tune never saw it.
    """
    parts: List[str] = []
    for i, msg in enumerate(messages):
        content = str(msg.get("content", "")).strip()
        if msg.get("role") == "assistant":
            parts.append(f"### Assistant:\n{content}")
        elif i == 0:
            task = content[len("Task:"):].strip() if content.startswith("Task:") else content
            if read_only:
                task += "\nRead-only: do not change any files."
            parts.append(f"### Task:\n{task}")
        else:
            obs = content
            suffix = "\nReply with the next JSON step object."
            if obs.endswith(suffix):
                obs = obs[: -len(suffix)].rstrip()
            parts.append(f"### Observation:\n{obs}")
    parts.append("### Assistant:\n")
    return "\n\n".join(parts)


def parse_local_step(text: str) -> str:
    """Strictly validate one planner JSON step; return canonical JSON.

    Unlike Planner.parse (forgiving: fences/prose), the local model must
    emit exactly one JSON object and nothing else (an <|endoftext|> or a
    following trajectory marker may trail it). run_terminal is rejected:
    it is never taught and never web-approved.
    """
    from agent.tool_registry import TOOL_REGISTRY

    cleaned = (text or "").strip()
    for marker in ("<|endoftext|>", "### Observation:", "### Assistant:",
                   "### Task:"):
        idx = cleaned.find(marker)
        if idx != -1:
            cleaned = cleaned[:idx].strip()
    if not cleaned.startswith("{"):
        raise KodraLocalError(
            f"KodraGPT output is not a JSON step object: {cleaned[:120]!r}")
    try:
        obj, end = json.JSONDecoder().raw_decode(cleaned)
    except ValueError as e:
        raise KodraLocalError(
            f"KodraGPT output is not valid JSON ({e}): {cleaned[:120]!r}") from None
    if cleaned[end:].strip():
        raise KodraLocalError(
            "KodraGPT output has trailing text after the JSON step: "
            f"{cleaned[end:end + 80]!r}")
    if not isinstance(obj, dict) or set(obj) - {"tool", "args", "rationale", "final"}:
        raise KodraLocalError(f"KodraGPT step has unexpected keys: {sorted(obj) if isinstance(obj, dict) else type(obj).__name__}")
    if "final" in obj:
        if set(obj) != {"final"} or not isinstance(obj["final"], str) \
                or not obj["final"].strip():
            raise KodraLocalError('KodraGPT "final" must be a non-empty string.')
        return json.dumps({"final": obj["final"]})
    tool = obj.get("tool")
    if tool == "run_terminal":
        raise KodraLocalError("KodraGPT chose run_terminal, which is never allowed here.")
    if not isinstance(tool, str) or tool not in TOOL_REGISTRY:
        raise KodraLocalError(f"KodraGPT chose unknown tool {tool!r}.")
    args = obj.get("args", {})
    if not isinstance(args, dict):
        raise KodraLocalError(f'KodraGPT "args" for {tool} must be an object.')
    rationale = obj.get("rationale", "")
    if not isinstance(rationale, str):
        raise KodraLocalError('KodraGPT "rationale" must be a string.')
    return json.dumps({"tool": tool, "args": args, "rationale": rationale})


class KodraLocalProvider(ModelProvider):
    """KodraGPT checkpoint as the agent brain (experimental).

    generate_fn(prompt, max_new_tokens, temperature) -> continuation text
    (NOT prompt+continuation). count_tokens(text) -> int for the context
    budget; defaults to a chars/3 estimate. Construction is torch-free:
    agent/local_kodra.py wires the real model/tokenizer, reusing the
    backend's already-loaded copy when running in the server.
    """

    name = "kodra"
    is_external = False

    def __init__(self, generate_fn: Callable[..., str],
                 count_tokens: Optional[Callable[[str], int]] = None,
                 context_length: int = 256,
                 max_new_tokens: Optional[int] = None,
                 temperature: Optional[float] = None,
                 trained_checkpoint_loaded: Union[bool, Callable[[], bool]] = False):
        self._generate = generate_fn
        self._count = count_tokens or (lambda t: max(1, len(t) // 3))
        self.context_length = int(context_length)
        self.max_new_tokens = int(max_new_tokens or os.environ.get(
            "KODRA_LOCAL_MAX_NEW_TOKENS", "96"))
        self.temperature = float(temperature if temperature is not None
                                 else os.environ.get("KODRA_LOCAL_TEMPERATURE", "0.1"))
        self.trained_checkpoint_loaded = trained_checkpoint_loaded
        self.last_brain = None

    def _fit_prompt(self, messages: List[Dict[str, str]],
                    read_only: bool) -> str:
        budget = self.context_length - self.max_new_tokens
        if budget <= 0:
            raise KodraLocalError(
                f"KodraGPT context ({self.context_length}) leaves no room "
                f"for a {self.max_new_tokens}-token step.")
        prompt = format_tool_prompt(messages, read_only=read_only)
        if self._count(prompt) <= budget:
            return prompt
        # Compact: task + most recent assistant/observation only, with
        # the observation truncated. Real repos overflow 256 tokens
        # quickly; if even the compact form does not fit, fail clearly
        # (hybrid then falls back to Gemini).
        compact_msgs = [messages[0]] + list(messages[-2:]) if len(messages) > 2 else list(messages)
        prompt = format_tool_prompt(compact_msgs, read_only=read_only)
        while self._count(prompt) > budget and len(prompt) > 200:
            # Shrink the last observation body, keep the markers/task.
            head, sep, tail = prompt.rpartition("### Observation:\n")
            if not sep or len(tail) < 80:
                break
            prompt = head + sep + tail[: len(tail) // 2] + "\n... [truncated]\n\n### Assistant:\n"
        if self._count(prompt) > budget:
            raise KodraLocalError(
                f"Task context ({self._count(prompt)} tokens) exceeds "
                f"KodraGPT's {self.context_length}-token window "
                f"(budget {budget} + {self.max_new_tokens} generated). "
                "Use hybrid/gemini mode or a narrower task.")
        return prompt

    def complete(self, system_prompt: str, messages: List[Dict[str, str]]) -> str:
        if not self.has_trained_checkpoint():
            raise KodraLocalError(
                "No trained KodraGPT checkpoint is loaded, so the local "
                "provider cannot drive the agent. Train/publish a "
                "checkpoint (TOOL_TRAINING.md) or use "
                "KODRA_AGENT_PROVIDER=hybrid/gemini.")
        if not messages:
            raise KodraLocalError("No task message for KodraGPT.")
        prompt = self._fit_prompt(messages, read_only="READ-ONLY" in (system_prompt or ""))
        try:
            continuation = self._generate(
                prompt, max_new_tokens=self.max_new_tokens,
                temperature=self.temperature)
        except KodraLocalError:
            raise
        except Exception as e:
            raise KodraLocalError(
                f"KodraGPT generation failed: {e.__class__.__name__}: {e}") from None
        step = parse_local_step(continuation)
        self.last_brain = "kodra"
        _record_brain("kodra")
        return step


class HybridProvider(ModelProvider):
    """KodraGPT first, Gemini fallback on any local failure.

    Both sides are built lazily via factories, so a missing checkpoint
    does not break startup (it just always falls back) and a missing
    GEMINI_API_KEY only matters if fallback is actually needed.
    """

    name = "hybrid"
    is_external = True  # Gemini may drive; approval gates still apply

    def __init__(self, local_factory: Callable[[], ModelProvider],
                 gemini_factory: Callable[[], ModelProvider]):
        self._local_factory = local_factory
        self._gemini_factory = gemini_factory
        self._local: Optional[ModelProvider] = None
        self._gemini: Optional[ModelProvider] = None
        self.last_brain = None
        self.last_fallback_reason: Optional[str] = None
        self.fallback_count = 0
        self.local_success_count = 0

    @property
    def trained_checkpoint_loaded(self) -> bool:  # type: ignore[override]
        try:
            return self._get_local().has_trained_checkpoint()
        except Exception:
            return False

    def _get_local(self) -> ModelProvider:
        if self._local is None:
            self._local = self._local_factory()
        return self._local

    def _get_gemini(self) -> ModelProvider:
        if self._gemini is None:
            self._gemini = self._gemini_factory()
        return self._gemini

    def complete(self, system_prompt: str, messages: List[Dict[str, str]]) -> str:
        try:
            text = self._get_local().complete(system_prompt, messages)
        except ProviderError as e:
            self.last_fallback_reason = str(e)
            self.fallback_count += 1
            try:
                text = self._get_gemini().complete(system_prompt, messages)
            except ProviderError as gemini_error:
                raise ProviderError(
                    f"KodraGPT local step failed ({e}); Gemini fallback "
                    f"also failed: {gemini_error}") from None
            self.last_brain = "gemini"
            _record_brain("gemini")
            return text
        self.local_success_count += 1
        self.last_brain = "kodra"
        _record_brain("kodra")
        return text


class ScriptedProvider(ModelProvider):
    """Deterministic provider for tests and demos: returns queued canned
    responses in order and records every call."""

    name = "scripted"
    # Stands in for an external brain in tests/demos, so permission
    # gating behaves as it does for Gemini.
    is_external = True

    def __init__(self, responses: List[str]):
        self._responses = list(responses)
        self.calls: List[Dict[str, Any]] = []

    def complete(self, system_prompt: str, messages: List[Dict[str, str]]) -> str:
        self.calls.append({"system_prompt": system_prompt, "messages": [dict(m) for m in messages]})
        if not self._responses:
            raise ProviderError("ScriptedProvider ran out of canned responses.")
        return self._responses.pop(0)


def build_provider(name: Optional[str] = None, model: Optional[str] = None,
                   api_key: Optional[str] = None,
                   local_factory: Optional[Callable[[], ModelProvider]] = None,
                   ) -> ModelProvider:
    """Factory honoring KODRA_AGENT_PROVIDER (default gemini).

    kodra/hybrid resolve the local provider via agent/local_kodra.py,
    which reuses the backend's loaded model when registered and
    otherwise lazy-loads the checkpoint from disk (singleton). Tests may
    inject local_factory to avoid torch entirely.
    """
    mode = resolve_provider_mode(name)
    if mode == "gemini":
        return GeminiProvider(api_key=api_key, model=model)

    def make_local() -> ModelProvider:
        if local_factory is not None:
            return local_factory()
        from agent.local_kodra import get_local_provider
        return get_local_provider()

    if mode == "kodra":
        return make_local()
    return HybridProvider(
        local_factory=make_local,
        gemini_factory=lambda: GeminiProvider(api_key=api_key, model=model),
    )
