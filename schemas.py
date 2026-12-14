"""Strict schemas for LLM replies. Anything that does not fit is treated as an agent failure."""
from typing import Literal

from pydantic import BaseModel, ConfigDict


class AnalystOut(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False, extra="ignore")
    allocation: dict[str, float]
    rationale: list[str]
    risk_flags: list[str]


class ReviewOut(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")
    verdict: Literal["approve", "approve_with_concerns", "reject"]
    concerns: list[str]
    unsupported_assumptions: list[str]
