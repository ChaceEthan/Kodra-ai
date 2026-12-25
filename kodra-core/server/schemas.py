"""
Request models for the Kodra backend API (torch-free, unit-testable).

Constraints here are the first line of defense for the generate/tokenize
endpoints: bounded input sizes and sane sampling parameters, rejected
with HTTP 422 by FastAPI/pydantic before any model code runs.
"""
from pydantic import BaseModel, Field


class TokenizeReq(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


class GenerateReq(BaseModel):
    prompt: str = Field(min_length=1, max_length=8000)
    max_new_tokens: int = Field(default=64, ge=1, le=512)
    temperature: float = Field(default=0.7, gt=0, le=2.0)
    top_k: int = Field(default=40, ge=0, le=200)
