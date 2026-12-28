"""
Request models for the Kodra backend API (torch-free, unit-testable).

Constraints here are the first line of defense for the generate/tokenize
endpoints: bounded input sizes and sane sampling parameters, rejected
with HTTP 422 by FastAPI/pydantic before any model code runs.
"""
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class TokenizeReq(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


class GenerateReq(BaseModel):
    prompt: str = Field(min_length=1, max_length=8000)
    max_new_tokens: int = Field(default=64, ge=1, le=256)
    temperature: float = Field(default=0.7, gt=0, le=2.0)
    top_k: int = Field(default=40, ge=0, le=200)


class ImageAttachmentReq(BaseModel):
    """One attached image, base64, request-scoped only. Real
    validation (mime whitelist, 4 MB, magic bytes, max 3) lives in
    server/vision.py; the length cap here is a first bound."""
    name: str = Field(default="image", max_length=120)
    mime_type: str = Field(max_length=40)
    data: str = Field(min_length=1, max_length=6_000_000)


class AudioAttachmentReq(BaseModel):
    """One recorded voice note, base64, request-scoped only. Real
    validation (mime whitelist, 6 MB, magic bytes, <=2 min) lives
    in server/voice_notes.py; length cap here is a first bound."""
    mime_type: str = Field(max_length=60)
    data: str = Field(min_length=1, max_length=9_000_000)
    duration_seconds: Optional[float] = Field(default=None, ge=0, le=600)


class AgentRunReq(BaseModel):
    """Dashboard Agent Chat request. mode='ask' is read-only; mode='run'
    may mutate only when approve_mutations is explicitly true for this
    task. run_terminal is never approved from the web (server/agent_api.py)."""
    # 16000: composer allows 12000 + bounded conversation context.
    task: str = Field(min_length=1, max_length=16000)
    mode: Literal["ask", "run"] = "ask"
    # Ask intelligence (PR #109): auto = one pass, deep = analyze +
    # verify passes. Ignored outside Ask.
    intelligence_mode: Literal["auto", "deep"] = "auto"
    # Idempotency: double taps / refresh resends never charge twice.
    client_request_id: Optional[str] = Field(default=None, max_length=80)
    approve_mutations: bool = False
    max_steps: int = Field(default=12, ge=1, le=20)
    images: List[ImageAttachmentReq] = Field(default_factory=list,
                                             max_length=3)
    audio: Optional[AudioAttachmentReq] = None


class GitHubFixReq(BaseModel):
    """Dashboard GitHub Fix request. Exactly one of issue/task; the
    GitHub token is server-side only (GITHUB_TOKEN env), never sent
    by the client. Logic lives in server/github_fix_api.py."""
    repo: str = Field(min_length=3, max_length=200)
    issue: Optional[int] = Field(default=None, ge=1)
    task: Optional[str] = Field(default=None, max_length=4000)
    dry_run: bool = False
    auto_merge: bool = False
