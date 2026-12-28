"""
Model providers for the Kodra Agent loop.

The loop talks to a pluggable provider, selected by
KODRA_AGENT_PROVIDER=gemini|kodra|hybrid (default gemini, for safety):

  - GeminiProvider: external brain via Google's Gemini REST API
    (stdlib urllib only - no new dependencies).
  - GroqProvider / OpenRouterProvider: OpenAI-compatible chat APIs
    (stdlib urllib), used as free-tier fallbacks when Gemini's quota
    is exhausted (HTTP 429) or it otherwise fails.
  - FallbackChainProvider: tries each configured provider in order
    (KodraGPT -> Gemini -> Groq -> OpenRouter) until one answers.
  - KodraLocalProvider: the loaded KodraGPT checkpoint itself, prompted
    in the exact tool-trajectory format it was fine-tuned on
    (datasets/tool_dataset.py). EXPERIMENTAL: context is 256 tokens and
    the model is ~5.85M params, so it can only handle tiny tasks; strict
    JSON validation rejects anything that is not one planner step.
  - HybridProvider: try KodraGPT first, then the external chain
    (Gemini -> Groq -> OpenRouter, configured ones only) on any local
    failure (invalid JSON, no checkpoint, context overflow).
    gemini mode is the same external chain without the local step.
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
import time
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
_GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

# Free-tier OpenAI-compatible fallbacks. Keys: console.groq.com /
# openrouter.ai. Only providers whose key is set join the chain.
DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"
_GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_OPENROUTER_MODEL = "openrouter/free"
_OPENROUTER_ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"


def v3_enabled() -> bool:
    return os.environ.get("KODRA_V3_ENABLED", "").strip().lower() in ("1","true","yes","on")

def v3_status() -> Dict[str, bool]:
    return {"enabled": v3_enabled(), "endpoint_configured": bool(os.environ.get("KODRA_V3_ENDPOINT")), "api_key_configured": bool(os.environ.get("KODRA_V3_API_KEY")), "model_configured": bool(os.environ.get("KODRA_V3_MODEL"))}

def configured_fallback_providers() -> List[str]:
    """External fallback brains with a key set, in chain order."""
    names = []
    if os.environ.get("GEMINI_API_KEY"):
        names.append("gemini")
    if os.environ.get("GROQ_API_KEY"):
        names.append("groq")
    if os.environ.get("OPENROUTER_API_KEY"):
        names.append("openrouter")
    return names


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


# Transient-failure cooldown (circuit breaker): when a brain returns
# 503 high-demand / 429 / timeout, skip it for a short window instead
# of paying that failure again on every agent step while the single
# run lock is held. Process-wide; cleared on success.
_cooldown_lock = threading.Lock()
_cooldown_until: Dict[str, float] = {}
_TRANSIENT_MARKERS = ("429", "503", "502", "504", "quota", "rate limit",
                      "resource_exhausted", "unavailable", "overloaded",
                      "high demand", "timeout", "timed out")


def _is_transient(error_text: str) -> bool:
    low = (error_text or "").lower()
    return any(k in low for k in _TRANSIENT_MARKERS)


def _cooldown_seconds() -> float:
    try:
        return max(0.0, float(os.environ.get(
            "KODRA_PROVIDER_COOLDOWN_SECONDS", "60")))
    except ValueError:
        return 60.0


def _mark_cooldown(name: str) -> None:
    seconds = _cooldown_seconds()
    if seconds > 0:
        with _cooldown_lock:
            _cooldown_until[name] = time.monotonic() + seconds


def _in_cooldown(name: str) -> bool:
    with _cooldown_lock:
        until = _cooldown_until.get(name, 0.0)
        if until and until <= time.monotonic():
            _cooldown_until.pop(name, None)
            return False
        return bool(until)


def _clear_cooldown(name: str) -> None:
    with _cooldown_lock:
        _cooldown_until.pop(name, None)


def clear_provider_cooldowns() -> None:
    """Test hook / manual reset."""
    with _cooldown_lock:
        _cooldown_until.clear()


def _is_build(system_prompt: Optional[str]) -> bool:
    """Build mode generates a whole HTML document in one reply, so it
    needs a bigger output budget, a longer timeout, and HTML (not
    planner-JSON) retry reminders than an agent step."""
    return "BUILD MODE" in (system_prompt or "")


def messages_have_images(messages) -> bool:
    return any(isinstance(m, dict) and m.get("images")
               for m in messages or [])


def messages_have_audio(messages) -> bool:
    return any(isinstance(m, dict) and m.get("audio")
               for m in messages or [])


# OpenAI-compatible model names that indicate real vision support.
# Anything else (e.g. openrouter/free, llama-3.3-70b-versatile) is
# skipped for image requests instead of silently ignoring the image.
_VISION_MODEL_MARKERS = ("vision", "-vl", "vl-", "gpt-4o", "gpt-4.1",
                         "claude", "gemini", "pixtral", "llava",
                         "qwen2-vl", "qwen2.5-vl", "llama-3.2-11b",
                         "llama-3.2-90b", "llama-4")


def model_supports_vision(model: str) -> bool:
    low = (model or "").lower()
    return any(marker in low for marker in _VISION_MODEL_MARKERS)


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
        self.timeout = timeout if timeout is not None else float(os.environ.get("KODRA_AGENT_TIMEOUT", "60"))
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
            entry = {"role": msg.get("role", "user"), "content": content}
            if isinstance(msg, dict) and msg.get("images"):
                entry["images"] = msg["images"]
            if isinstance(msg, dict) and msg.get("audio"):
                entry["audio"] = msg["audio"]
            trimmed.append(entry)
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
            parts = [{"text": msg.get("content", "")}]
            images = msg.get("images")
            for img in images or []:
                # Gemini vision: inline_data parts. Base64 is passed
                # through for this request only, never logged.
                parts.append({"inline_data": {
                    "mime_type": img.get("mime_type", "image/png"),
                    "data": img.get("data", "")}})
            audio = msg.get("audio")
            if audio:
                # Gemini audio understanding (voice-note
                # transcription): same inline_data, request only.
                parts.append({"inline_data": {
                    "mime_type": audio.get("mime_type", "audio/webm"),
                    "data": audio.get("data", "")}})
            contents.append({"role": role, "parts": parts})
        generation_config: Dict[str, Any] = {
            "temperature": 0.2,
            "maxOutputTokens": (16384 if _is_build(system_prompt)
                                else self._MAX_OUTPUT_TOKENS),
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
    def _parse_response(cls, payload: Dict[str, Any], build: bool = False) -> str:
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
                if build and "<html" in text.lower():
                    return text  # truncated site: build_api salvages it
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
        return self._parse_response(payload, build=_is_build(system_prompt))

    def complete(self, system_prompt: str, messages: List[Dict[str, str]]) -> str:
        """Retry empty/truncated 200s (thinking ate the budget, transient
        empty candidate) up to 2 times: first with low thinking and a
        concise-step reminder, then with a much smaller context. Blocked
        (safety) responses and HTTP errors surface immediately."""
        if messages_have_images(messages) or messages_have_audio(messages):
            # Vision Q&A / voice transcription: plain-text answer, no planner-JSON retry
            # reminders (they would corrupt the image answer).
            attempts = [(messages, True, None)]
        elif _is_build(system_prompt):
            attempts = [
                (messages, True, None),
                (messages + [{"role": "user", "content":
                              "Reply with ONLY the complete HTML document, "
                              "compact (under 16000 characters), ending "
                              "with </html>. No explanation."}],
                 True, self._MAX_CONTEXT_CHARS // 2),
            ]
        else:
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

class _EmptyChatResponse(ProviderError):
    """HTTP 200 but no usable message text (retryable)."""


class OpenAICompatibleProvider(ModelProvider):
    """Chat-completions provider speaking the OpenAI wire format
    (Groq, OpenRouter). Same planner protocol as Gemini: system prompt
    + conversation in, one raw JSON step text out."""

    is_external = True
    endpoint = ""
    api_key_env = ""
    model_env = ""
    default_model = ""
    signup_hint = ""
    extra_headers: Dict[str, str] = {}
    _MAX_OUTPUT_TOKENS = 4096
    _MAX_CONTEXT_CHARS = 60000

    def __init__(self, api_key: Optional[str] = None,
                 model: Optional[str] = None,
                 timeout: Optional[float] = None):
        self.api_key = (api_key if api_key is not None
                        else os.environ.get(self.api_key_env, ""))
        self.model = (model or os.environ.get(self.model_env)
                      or self.default_model)
        self.timeout = (timeout if timeout is not None else float(
            os.environ.get("KODRA_AGENT_TIMEOUT", "60")))
        if not self.api_key:
            raise ProviderError(
                f"{self.api_key_env} is not set. Get a free key at "
                f"{self.signup_hint} and set {self.api_key_env} in your "
                "environment (Render -> Environment) to enable the "
                f"{self.name} fallback.")

    def _build_request(self, system_prompt: str,
                       messages: List[Dict[str, str]],
                       context_budget: Optional[int] = None
                       ) -> urllib.request.Request:
        if messages_have_audio(messages):
            raise ProviderError(
                f"{self.name} model {self.model} cannot transcribe "
                "voice notes here; skipping it for this audio request.")
        if messages_have_images(messages) and \
                not model_supports_vision(self.model):
            # Skip honestly: a text-only brain would ignore the
            # image and answer about something else entirely.
            raise ProviderError(
                f"{self.name} model {self.model} does not support "
                "vision; skipping it for this image request.")
        chat = [{"role": "system", "content": system_prompt}]
        for msg in GeminiProvider._trim_messages(messages, context_budget):
            role = "assistant" if msg.get("role") == "assistant" else "user"
            images = msg.get("images")
            if images:
                parts = [{"type": "text",
                          "text": msg.get("content", "")}]
                for img in images:
                    parts.append({"type": "image_url", "image_url": {
                        "url": "data:%s;base64,%s" % (
                            img.get("mime_type", "image/png"),
                            img.get("data", ""))}})
                chat.append({"role": role, "content": parts})
            else:
                chat.append({"role": role,
                             "content": msg.get("content", "")})
        body = {
            "model": self.model,
            "messages": chat,
            "temperature": 0.2,
            "max_tokens": (8192 if _is_build(system_prompt)
                           else self._MAX_OUTPUT_TOKENS),
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        headers.update(self.extra_headers)
        return urllib.request.Request(
            self.endpoint, data=json.dumps(body).encode("utf-8"),
            headers=headers, method="POST")

    def _parse_response(self, payload: Dict[str, Any],
                        build: bool = False) -> str:
        if not isinstance(payload, dict):
            raise _EmptyChatResponse(
                f"{self.name} returned a malformed response (not an object).")
        # OpenRouter can return HTTP 200 with an error object.
        error = payload.get("error")
        if isinstance(error, dict) and error.get("message"):
            detail = str(error["message"])[:300]
            if self.api_key and self.api_key in detail:
                detail = detail.replace(self.api_key, "[redacted]")
            code = error.get("code")
            raise ProviderError(
                f"{self.name} API request failed"
                f"{f': HTTP {code}' if code else ''} "
                f"(model={self.model}). {detail}")
        choices = payload.get("choices") or []
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            message = choice.get("message") or {}
            content = message.get("content") if isinstance(message, dict) else None
            if isinstance(content, list):  # content-parts form
                content = "".join(
                    str(part.get("text", "")) for part in content
                    if isinstance(part, dict))
            text = content if isinstance(content, str) else ""
            if not text.strip():
                continue
            if choice.get("finish_reason") == "length":
                if build and "<html" in text.lower():
                    return text  # truncated site: build_api salvages it
                raise _EmptyChatResponse(
                    f"{self.name} response was truncated before completing "
                    "(finish_reason=length).")
            return text
        finish = ""
        if choices and isinstance(choices[0], dict):
            finish = str(choices[0].get("finish_reason") or "")
        suffix = f" (finish_reason={finish})" if finish else ""
        raise _EmptyChatResponse(
            f"{self.name} returned an empty response{suffix}.")

    def _complete_once(self, system_prompt: str,
                       messages: List[Dict[str, str]],
                       context_budget: Optional[int] = None) -> str:
        request = self._build_request(system_prompt, messages,
                                      context_budget=context_budget)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as e:
            # Upstream message only (names the fix, e.g. quota/model);
            # never the key or the full body. HTTP 429 surfaces as a
            # ProviderError so the fallback chain moves to the next brain.
            detail = ""
            try:
                payload = json.loads(e.read().decode("utf-8"))
                err = payload.get("error") if isinstance(payload, dict) else None
                if isinstance(err, dict):
                    detail = str(err.get("message", ""))[:300]
                elif isinstance(err, str):
                    detail = err[:300]
            except Exception:
                detail = ""
            if self.api_key and self.api_key in detail:
                detail = detail.replace(self.api_key, "[redacted]")
            suffix = f" {detail}" if detail else ""
            raise ProviderError(
                f"{self.name} API request failed: HTTP {e.code} {e.reason} "
                f"(model={self.model}).{suffix}")
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ProviderError(
                f"{self.name} API request failed: "
                f"{e.__class__.__name__}: {e}.")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise _EmptyChatResponse(
                f"{self.name} returned a non-JSON response.")
        return self._parse_response(payload, build=_is_build(system_prompt))

    def complete(self, system_prompt: str,
                 messages: List[Dict[str, str]]) -> str:
        """Retry empty/truncated 200s up to 2 times (concise-step
        reminder, then smaller context), like GeminiProvider. HTTP
        errors (incl. 429 quota) surface immediately for the chain."""
        if messages_have_images(messages) or messages_have_audio(messages):
            attempts = [(messages, None)]
        elif _is_build(system_prompt):
            attempts = [
                (messages, None),
                (messages + [{"role": "user", "content":
                              "Reply with ONLY the complete HTML "
                              "document, compact (under 16000 "
                              "characters), ending with </html>. "
                              "No explanation."}],
                 self._MAX_CONTEXT_CHARS // 2),
            ]
        else:
            attempts = [
                (messages, None),
                (messages + [{"role": "user", "content":
                              "Your previous reply was empty. Reply now with "
                              "exactly one short JSON step object and "
                              "nothing else."}],
                 self._MAX_CONTEXT_CHARS // 2),
                (messages + [{"role": "user", "content":
                              "Reply with exactly one short JSON step object: "
                              '{"tool": "<name>", "args": {...}} or '
                              '{"final": "<answer>"}. No prose.'}],
                 self._MAX_CONTEXT_CHARS // 4),
            ]
        last_error: Optional[_EmptyChatResponse] = None
        for attempt_messages, budget in attempts:
            try:
                text = self._complete_once(system_prompt, attempt_messages,
                                           context_budget=budget)
                self.last_brain = self.name
                _record_brain(self.name)
                return text
            except _EmptyChatResponse as e:
                last_error = e
        raise ProviderError(
            f"{last_error} Retried twice with reduced context; "
            "try a narrower task.") from None


class GroqProvider(OpenAICompatibleProvider):
    name = "groq"
    endpoint = _GROQ_ENDPOINT
    api_key_env = "GROQ_API_KEY"
    model_env = "GROQ_MODEL"
    default_model = DEFAULT_GROQ_MODEL
    signup_hint = "console.groq.com (free tier)"


class OpenRouterProvider(OpenAICompatibleProvider):
    name = "openrouter"
    endpoint = _OPENROUTER_ENDPOINT
    api_key_env = "OPENROUTER_API_KEY"
    model_env = "OPENROUTER_MODEL"
    default_model = DEFAULT_OPENROUTER_MODEL
    signup_hint = "openrouter.ai (free models)"
    extra_headers = {"X-Title": "Kodra"}

class KodraV3Provider(OpenAICompatibleProvider):
    """Kodra v3 (Qwen LoRA merged) served via OpenAI-compatible endpoint.
    Default OFF; only joins chain when KODRA_V3_ENABLED and endpoint set.
    Validates planner JSON so non-JSON triggers fallback."""
    name = "kodra_v3"
    api_key_env = "KODRA_V3_API_KEY"
    model_env = "KODRA_V3_MODEL"
    default_model = "kodra-v3"
    signup_hint = "your v3 inference host"
    def __init__(self, api_key=None, model=None, timeout=None, endpoint=None):
        self.endpoint = (endpoint or os.environ.get("KODRA_V3_ENDPOINT", "")).strip()
        if not self.endpoint:
            raise ProviderError("KODRA_V3_ENDPOINT is not set.")
        # bypass key-required check: key optional for self-hosted llama-server
        self.api_key = api_key if api_key is not None else os.environ.get(self.api_key_env, "")
        self.model = model or os.environ.get(self.model_env) or self.default_model
        self.timeout = timeout if timeout is not None else float(os.environ.get("KODRA_V3_TIMEOUT", os.environ.get("KODRA_AGENT_TIMEOUT", "60")))
    def complete(self, system_prompt, messages):
        text = super().complete(system_prompt, messages)
        if _is_build(system_prompt) or "READ-ONLY" in (system_prompt or ""):
            return text
        try:
            obj = json.loads(text.strip())
        except Exception:
            raise ProviderError("kodra_v3 returned non-JSON planner step; falling back.") from None
        if not isinstance(obj, dict) or not (obj.get("tool") or obj.get("final") is not None):
            raise ProviderError("kodra_v3 returned invalid planner JSON; falling back.")
        return text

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
        if messages_have_images(messages):
            raise KodraLocalError(
                "KodraGPT cannot read images; a vision provider is "
                "required for this request.")
        if messages_have_audio(messages):
            raise KodraLocalError(
                "KodraGPT cannot hear voice notes; an audio provider "
                "is required for this request.")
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


class FallbackChainProvider(ModelProvider):
    """Try each configured brain in order until one answers.

    Entries are (brain name, lazy factory) pairs, e.g. hybrid mode:
    kodra -> gemini -> groq -> openrouter (only configured external
    keys are included by build_provider). Any ProviderError - local
    invalid JSON / context overflow, Gemini HTTP 429 quota, timeout,
    empty response - moves to the next brain. Factories are lazy and
    cached, so a missing checkpoint/key only matters if reached.
    """

    name = "chain"
    is_external = True  # an external brain may drive; gates still apply

    _LABELS = {"kodra": "KodraGPT", "kodra_v3": "Kodra v3", "gemini": "Gemini",
               "groq": "Groq", "openrouter": "OpenRouter"}

    def __init__(self, entries: List[Tuple[str, Callable[[], ModelProvider]]],
                 mode_name: Optional[str] = None):
        if not entries:
            raise ProviderError("No provider configured for the fallback chain.")
        self._entries = list(entries)
        self._mode_name = mode_name
        self._built: Dict[str, ModelProvider] = {}
        self.last_brain = None
        self.last_fallback_reason: Optional[str] = None
        self.fallback_count = 0
        self.local_success_count = 0

    @property
    def provider_mode(self) -> str:
        return self._mode_name or self.name

    @property
    def chain(self) -> List[str]:
        return [name for name, _ in self._entries]

    def _get(self, name: str,
             factory: Callable[[], ModelProvider]) -> ModelProvider:
        if name not in self._built:
            self._built[name] = factory()
        return self._built[name]

    @property
    def trained_checkpoint_loaded(self) -> bool:  # type: ignore[override]
        for name, factory in self._entries:
            if name != "kodra":
                continue
            try:
                return self._get(name, factory).has_trained_checkpoint()
            except Exception:
                return False
        return False

    def complete(self, system_prompt: str, messages: List[Dict[str, str]]) -> str:
        failures: List[Tuple[str, str]] = []
        entries = list(self._entries)
        read_only = ("READ-ONLY" in (system_prompt or "")
                     or "BUILD MODE" in (system_prompt or ""))
        if messages_have_images(messages) or messages_have_audio(messages):
            # Only media-capable external brains may answer; KodraGPT
            # and text-only fallbacks must never "answer" an image
            # question from the codebase instead.
            vision_entries = [e for e in entries if e[0] not in ("kodra", "kodra_v3")]
            if vision_entries:
                entries = vision_entries
        if read_only and len(entries) > 1:
            # Ask mode reliability: KodraGPT (256-token context) often
            # emits VALID JSON tool calls, so hybrid fallback never
            # engages while it burns the small Ask step budget reading
            # the wrong files, then the run fails generically. In
            # read-only Ask, external brains go first. When an external
            # brain is configured KodraGPT is skipped entirely in Ask:
            # CPU generation as "last resort" held the single run lock
            # for minutes (next Ask -> 409) and rarely answers well.
            external = [e for e in entries if e[0] not in ("kodra", "kodra_v3")]
            entries = external or entries
        import logging as _logging
        _log = _logging.getLogger("kodra.accounts")
        for index, (name, factory) in enumerate(entries):
            if _in_cooldown(name) and index < len(entries) - 1:
                _log.warning(
                    "kodra provider skipped name=%s reason=cooldown", name)
                failures.append((name, "cooling down after a transient "
                                       "failure"))
                self.fallback_count += 1
                continue
            started = time.monotonic()
            _log.warning("kodra provider attempt name=%s read_only=%s",
                         name, read_only)
            provider = None
            saved_timeout = None
            try:
                provider = self._get(name, factory)
                if read_only and isinstance(
                        getattr(provider, "timeout", None), (int, float)):
                    # Cap each Ask attempt so one slow free brain cannot
                    # hold the run lock through 60s x retries x steps.
                    # Build is ONE big generation, not steps: the 25s
                    # Ask cap killed large sites mid-write, so Build
                    # gets a longer per-brain budget instead.
                    build_mode = _is_build(system_prompt)
                    try:
                        cap = float(os.environ.get(
                            "KODRA_BUILD_PROVIDER_TIMEOUT", "90")
                            if build_mode else os.environ.get(
                            "KODRA_ASK_PROVIDER_TIMEOUT", "25"))
                    except ValueError:
                        cap = 90.0 if build_mode else 25.0
                    if provider.timeout != cap and (
                            build_mode or provider.timeout > cap):
                        saved_timeout = provider.timeout
                        provider.timeout = cap
                try:
                    text = provider.complete(system_prompt, messages)
                except ProviderError as first_error:
                    if (not _is_transient(str(first_error))
                            or name == "kodra"
                            or any(n != "kodra"
                                   for n, _ in entries[index + 1:])):
                        raise
                    _log.warning(
                        "kodra provider transient name=%s error=%s; "
                        "retrying once after backoff",
                        name, str(first_error)[:300])
                    time.sleep(2)
                    text = provider.complete(system_prompt, messages)
            except Exception as e:  # ProviderError + factory surprises
                elapsed = time.monotonic() - started
                _log.warning(
                    "kodra provider failed name=%s elapsed=%.1fs error=%s",
                    name, elapsed, str(e)[:300])
                if _is_transient(str(e)):
                    _mark_cooldown(name)
                failures.append((name, str(e)))
                self.last_fallback_reason = str(e)
                if index < len(entries) - 1:
                    self.fallback_count += 1
                continue
            finally:
                if provider is not None and saved_timeout is not None:
                    provider.timeout = saved_timeout
            _clear_cooldown(name)
            _log.warning("kodra provider ok name=%s elapsed=%.1fs",
                         name, time.monotonic() - started)
            if name == "kodra":
                self.local_success_count += 1
            self.last_brain = provider.last_brain or name
            _record_brain(self.last_brain)
            return text
        parts = []
        for i, (name, error) in enumerate(failures):
            label = self._LABELS.get(name, name)
            if i == 0:
                parts.append(f"{label} local step failed ({error})"
                             if name == "kodra"
                             else f"{label} step failed ({error})")
            else:
                parts.append(f"{label} fallback also failed: {error}")
        error = ProviderError("; ".join(parts))
        # Server-side only: every brain that was actually tried
        # (OpenRouter free included when configured) and why it
        # failed, so Build can log/classify per brain instead of
        # collapsing the chain into one "busy" (PR #102). Never
        # sent to users - friendly messages replace it.
        error.failures = list(failures)  # type: ignore[attr-defined]
        raise error from None


class HybridProvider(FallbackChainProvider):
    """KodraGPT first, then the external chain (Gemini, then any
    configured Groq/OpenRouter fallbacks) on any local failure."""

    name = "hybrid"

    def __init__(self, local_factory: Optional[Callable[[], ModelProvider]] = None,
                 gemini_factory: Optional[Callable[[], ModelProvider]] = None,
                 extra_factories: Optional[
                     List[Tuple[str, Callable[[], ModelProvider]]]] = None,
                 entries: Optional[
                     List[Tuple[str, Callable[[], ModelProvider]]]] = None):
        if entries is None:
            entries = [("kodra", local_factory), ("gemini", gemini_factory)]
            entries.extend(extra_factories or [])
        super().__init__(entries, mode_name="hybrid")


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


def _external_chain_entries(
        model: Optional[str] = None,
        api_key: Optional[str] = None,
) -> List[Tuple[str, Callable[[], ModelProvider]]]:
    """Configured external brains in fallback order: Gemini -> Groq ->
    OpenRouter. A brain joins only when its key is set (Gemini also
    when an explicit api_key is passed)."""
    entries: List[Tuple[str, Callable[[], ModelProvider]]] = []
    if api_key or os.environ.get("GEMINI_API_KEY"):
        entries.append(("gemini",
                        lambda: GeminiProvider(api_key=api_key, model=model)))
    if os.environ.get("GROQ_API_KEY"):
        entries.append(("groq", lambda: GroqProvider()))
    if os.environ.get("OPENROUTER_API_KEY"):
        entries.append(("openrouter", lambda: OpenRouterProvider()))
    return entries


def build_provider(name: Optional[str] = None, model: Optional[str] = None,
                   api_key: Optional[str] = None,
                   local_factory: Optional[Callable[[], ModelProvider]] = None,
                   ) -> ModelProvider:
    """Factory honoring KODRA_AGENT_PROVIDER (default gemini).

    gemini mode: external fallback chain Gemini -> Groq -> OpenRouter
    (configured keys only; a Gemini 429/quota failure moves on).
    hybrid mode: KodraGPT first, then that same external chain.
    kodra mode: local checkpoint only, no external fallback.
    kodra/hybrid resolve the local provider via agent/local_kodra.py,
    which reuses the backend's loaded model when registered and
    otherwise lazy-loads the checkpoint from disk (singleton). Tests may
    inject local_factory to avoid torch entirely.
    """
    mode = resolve_provider_mode(name)

    def make_local() -> ModelProvider:
        if local_factory is not None:
            return local_factory()
        from agent.local_kodra import get_local_provider
        return get_local_provider()

    if mode == "kodra":
        return make_local()

    external = _external_chain_entries(model=model, api_key=api_key)
    v3_entries = [("kodra_v3", lambda: KodraV3Provider())] if (v3_enabled() and os.environ.get("KODRA_V3_ENDPOINT")) else []
    if mode == "gemini":
        if v3_entries:
            return FallbackChainProvider(v3_entries + external, mode_name="gemini")
        if not external:
            # Preserve the helpful setup error when nothing is configured.
            return GeminiProvider(api_key=api_key, model=model)
        if len(external) == 1 and external[0][0] == "gemini":
            return GeminiProvider(api_key=api_key, model=model)
        return FallbackChainProvider(external, mode_name="gemini")

    # hybrid: local first; external chain may be empty (local-only
    # until a key is added - failures then surface the local error).
    entries: List[Tuple[str, Callable[[], ModelProvider]]] = list(v3_entries)
    entries.append(("kodra", make_local))
    entries.extend(external)
    return HybridProvider(entries=entries)
