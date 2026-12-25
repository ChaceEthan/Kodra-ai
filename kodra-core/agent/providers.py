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

    def _build_request(self, system_prompt: str, messages: List[Dict[str, str]]) -> urllib.request.Request:
        contents = []
        for msg in messages:
            role = "model" if msg.get("role") == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": msg.get("content", "")}]})
        body = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {"temperature": 0.2},
        }
        return urllib.request.Request(
            _GEMINI_ENDPOINT.format(model=self.model),
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": self.api_key},
            method="POST",
        )

    @staticmethod
    def _parse_response(payload: Dict[str, Any]) -> str:
        try:
            parts = payload["candidates"][0]["content"]["parts"]
            text = "".join(part.get("text", "") for part in parts)
        except (KeyError, IndexError, TypeError, AttributeError):
            raise ProviderError("Gemini returned a malformed response (no candidate text).")
        if not text.strip():
            raise ProviderError("Gemini returned an empty response.")
        return text

    def complete(self, system_prompt: str, messages: List[Dict[str, str]]) -> str:
        request = self._build_request(system_prompt, messages)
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
            raise ProviderError("Gemini returned a non-JSON response.")
        return self._parse_response(payload)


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
