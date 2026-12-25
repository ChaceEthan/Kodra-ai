"""
Model providers for the Kodra Agent loop.

KodraGPT (Phase 1, ~4.83M parameters, character-level, no instruction
tuning) cannot emit structured tool calls, so it cannot drive the agent
loop yet. The loop therefore talks to a pluggable provider:

  - GeminiProvider: the default real provider, via Google's Gemini REST
    API (stdlib urllib only - no new dependencies). This is an EXTERNAL
    model acting as the agent's brain until KodraGPT is instruction-tuned
    well enough to do it itself. Nothing here should be read as "KodraGPT
    is the agent".
  - ScriptedProvider: canned responses for tests/demos, no network.

A provider only turns (system prompt + conversation) into raw model text.
Parsing that text into tool requests is agent/planner.py's job; deciding
whether a tool may run is agent/permissions.py's job.
"""
import json
import os
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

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


class ModelProvider(ABC):
    """Interface every agent-loop model provider implements."""

    name: str = "provider"
    # True when completions come from an external model (not KodraGPT).
    # PermissionPolicy uses this: autonomous mutation is allowed only with
    # a trained checkpoint OR an external provider (plus approval gates).
    is_external: bool = False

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
                return self._complete_once(system_prompt, attempt_messages,
                                           low_thinking=low_thinking,
                                           context_budget=budget)
            except _EmptyGeminiResponse as e:
                last_error = e
                if not e.retryable:
                    raise ProviderError(str(e)) from None
        raise ProviderError(
            f"{last_error} Retried twice with low thinking and reduced "
            "context; try a narrower task.") from None

class ScriptedProvider(ModelProvider):
    """Deterministic provider for tests and demos: returns queued canned
    responses in order and records every call."""

    name = "scripted"
    is_external = False

    def __init__(self, responses: List[str]):
        self._responses = list(responses)
        self.calls: List[Dict[str, Any]] = []

    def complete(self, system_prompt: str, messages: List[Dict[str, str]]) -> str:
        self.calls.append({"system_prompt": system_prompt, "messages": [dict(m) for m in messages]})
        if not self._responses:
            raise ProviderError("ScriptedProvider ran out of canned responses.")
        return self._responses.pop(0)


def build_provider(name: str = "gemini", model: Optional[str] = None,
                   api_key: Optional[str] = None) -> ModelProvider:
    """Factory for the CLI/runtime. Raises ProviderError with setup
    instructions for unknown providers or a missing API key."""
    normalized = (name or "gemini").strip().lower()
    if normalized == "gemini":
        return GeminiProvider(api_key=api_key, model=model)
    raise ProviderError(
        f"Unknown agent model provider '{name}'. Available: gemini "
        "(set GEMINI_API_KEY; optionally KODRA_AGENT_MODEL). KodraGPT "
        "itself cannot drive the agent loop yet - it has no instruction "
        "tuning / tool-calling ability."
    )
