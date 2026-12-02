"""Pydantic output schemas (parsed with PydanticOutputParser)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Finding(BaseModel):
    # reason comes FIRST on purpose: in JSON mode the model writes fields in schema order, so putting the
    # decision first made qwen2.5-coder answer "vulnerable": false for every function before any analysis.
    reason: str = Field(description="short analysis of buffers, pointers and frees, written before deciding")
    vulnerable: bool = Field(description="true if the function contains the vulnerability")
    cwe: Literal["CWE-787", "CWE-476", "CWE-416", "none"] = Field(description="CWE id, or none if not vulnerable")
    line: str = Field(description="exact buggy line copied as text (not a line number); empty if not vulnerable")


class Verdict(BaseModel):
    verdict: Literal["correct", "incorrect"] = Field(description="is the finding correct?")
    confidence: int = Field(ge=0, le=4, description="0 = guessing ... 4 = certain")
    reason: str = Field(description="one-sentence reason")


class VerdictCoT(BaseModel):
    reasoning: str = Field(description="step-by-step analysis written before the verdict")
    verdict: Literal["correct", "incorrect"] = Field(description="is the finding correct?")
    confidence: int = Field(ge=0, le=4, description="0 = guessing ... 4 = certain")
    reason: str = Field(description="one-sentence reason")


def verdict_schema_for(strategy: str) -> type[BaseModel]:
    return VerdictCoT if strategy == "judge_cot" else Verdict
