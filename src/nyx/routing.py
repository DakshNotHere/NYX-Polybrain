"""Deterministic role and capacity policy, separate from provider I/O."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

ROLES = (
    "conversation",
    "reasoning",
    "research",
    "planning",
    "reflection",
    "evaluation",
)


class Capability(BaseModel):
    """Probed capabilities. Unknown values stay unknown."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    digest: str = Field(min_length=1)
    context: int = Field(gt=0)
    modalities: list[str] = ["text"]
    scopes: list[str] = ["local"]
    structured: bool
    streaming: bool
    first_seconds: float = Field(ge=0)
    total_seconds: float = Field(ge=0)
    load_seconds: float | None = Field(default=None, ge=0)
    tokens_per_second: float | None = Field(default=None, gt=0)
    quality: dict[str, float]
    cost_per_1k: float | None = Field(default=None, ge=0)
    model_bytes: int | None = Field(default=None, ge=0)
    vram_bytes: int | None = Field(default=None, ge=0)
    peak_ram_percent: float | None = Field(default=None, ge=0, le=100)
    probes: dict[str, Any] = {}

    @model_validator(mode="after")
    def validate_quality(self):
        if any(
            role not in ROLES or not 0 <= score <= 1
            for role, score in self.quality.items()
        ):
            raise ValueError("invalid role score")
        return self


@dataclass
class PressureGate:
    """Hysteresis for background work. Supply elapsed time from a monotonic clock."""

    high: float = 85.0
    low: float = 75.0
    dwell: float = 10.0
    paused: bool = False
    since_low: float | None = None

    def __post_init__(self):
        if not 0 <= self.low < self.high <= 100 or self.dwell < 0:
            raise ValueError("invalid pressure limits")

    def available(self, percent: float | None, now: float) -> bool:
        if percent is None or not 0 <= percent < self.high:
            self.since_low = None
            self.paused = True
        elif self.paused:
            if percent >= self.low:
                self.since_low = None
            else:
                if self.since_low is None:
                    self.since_low = now
                if now - self.since_low >= self.dwell:
                    self.paused = False
                    self.since_low = None
        return not self.paused


def choose(
    profiles: dict[str, Capability],
    role: str,
    input_tokens: int,
    output_tokens: int,
    *,
    preferred: str | None = None,
    fixed: str | None = None,
    scope: str = "local",
    modality: str = "text",
    quality_floor: float = 0.5,
    max_first_seconds: float | None = None,
    deadline: float | None = None,
    budget: int | None = None,
    max_cost: float | None = None,
    capacity: bool = True,
    available_bytes: int | None = None,
    structured: bool | None = None,
    streaming: bool | None = None,
) -> dict[str, Any]:
    """Filter hard constraints before ranking. Return an inspectable decision."""
    total = input_tokens + output_tokens
    if input_tokens < 0 or output_tokens <= 0 or not 0 <= quality_floor <= 1:
        raise ValueError("invalid route limits")
    if structured is None:
        structured = role != "conversation"
    if streaming is None:
        streaming = role == "conversation"
    eligible: dict[str, Any] = {}
    excluded: dict[str, list[str]] = {}
    ranks = []
    for name, profile in profiles.items():
        quality = profile.quality.get(role)
        cost = (
            None if profile.cost_per_1k is None else total * profile.cost_per_1k / 1000
        )
        speed = profile.tokens_per_second
        seconds = (
            profile.first_seconds + max(output_tokens - 1, 0) / speed if speed else None
        )
        reasons = []
        if fixed is not None and name != fixed:
            reasons.append("fixed_model")
        if not capacity:
            reasons.append("capacity")
        if available_bytes is not None and (
            profile.model_bytes is None or profile.model_bytes > available_bytes
        ):
            reasons.append("memory")
        if scope not in profile.scopes:
            reasons.append("scope")
        if modality not in profile.modalities:
            reasons.append("modality")
        if total > profile.context:
            reasons.append("context")
        if structured and not profile.structured:
            reasons.append("structured")
        if streaming and not profile.streaming:
            reasons.append("streaming")
        if budget is not None and total > budget:
            reasons.append("budget")
        if max_cost is not None and (cost is None or cost > max_cost):
            reasons.append("cost")
        if max_first_seconds is not None and profile.first_seconds > max_first_seconds:
            reasons.append("latency")
        if deadline is not None and (seconds is None or seconds > deadline):
            reasons.append("deadline")
        if quality is None or quality < quality_floor:
            reasons.append("quality")
        if reasons or quality is None:
            excluded[name] = reasons
            continue
        eligible[name] = {"quality": quality, "cost": cost, "estimate_seconds": seconds}
        ranks.append(
            (-quality, cost if cost is not None else math.inf, name != preferred, name)
        )
    return {
        "role": role,
        "selected": min(ranks)[-1] if ranks else None,
        "eligible": eligible,
        "excluded": excluded,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
    }
