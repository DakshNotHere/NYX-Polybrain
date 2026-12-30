"""Local configuration, identity and time sources."""

import hashlib
import json
import os
import time
import tomllib
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


def uid():
    return str(uuid4())


def encode(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


class Clock:
    now = staticmethod(time.time)
    elapsed = staticmethod(time.monotonic)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Profile(Strict):
    core: str = Field(
        default="Speak candidly, with curiosity and dry wit when it fits.",
        min_length=1,
        max_length=2000,
    )
    rules: dict[str, str] = {
        "humor": "Be playful when invited. Drop the joke when the user is frustrated.",
        "correction": "Own mistakes directly. Say what changed and distinguish evidence from guesses.",
    }
    preferences: dict[str, str] = {}
    provenance: str = "Provisional foundation voice, not a recovered historical profile"


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    home: Path
    profile: Literal["demo", "live"] = "demo"
    endpoint: str = "http://127.0.0.1:11434"
    models: list[str] = []
    roots: list[Path] = []
    serial: bool = False
    context: int = Field(4096, ge=2048, le=131072)
    deadline: float = Field(90, gt=0)
    stall: float = Field(20, gt=0)
    tool_deadline: float = Field(10, gt=0)
    lease: float = Field(30, gt=0)
    max_steps: int = Field(8, gt=0)
    max_attempts: int = Field(12, gt=0)
    max_tools: int = Field(8, gt=0)
    tokens: int = Field(24000, gt=0)
    daily: int = Field(60000, gt=0)
    active_seconds: float = Field(600, gt=0)
    max_active: int = Field(2, gt=0)
    high: int = Field(85, le=100)
    low: int = Field(75, ge=0)
    cool_seconds: float = Field(10, ge=0)
    quiet_start: int = Field(0, ge=0, le=23)
    quiet_end: int = Field(0, ge=0, le=23)
    background: bool = True
    baseline: bool = False
    coordination: Literal["auto", "reviewed", "single"] = "auto"
    chat_hits: int = Field(5, ge=1, le=20)
    research_hits: int = Field(15, ge=1, le=50)

    @model_validator(mode="after")
    def validate_config(self):
        if self.high <= self.low:
            raise ValueError("memory thresholds overlap")
        for root in self.roots:
            if root.anchor.startswith(("\\\\", "//")):
                raise ValueError("local roots required")
            r = root.resolve()
            if (
                not root.is_absolute()
                or self.home.resolve().is_relative_to(r)
                or r.is_relative_to(self.home.resolve())
                or r == Path(r.anchor)
                or r == Path.home()
                or r == Path.home() / "Downloads"
            ):
                raise ValueError(
                    "choose a dedicated absolute evidence directory outside NYX state"
                )
        return self

    @property
    def demo(self):
        return self.profile == "demo"

    @property
    def collaborative(self):
        return (
            not self.baseline
            and self.coordination != "single"
            and (self.coordination == "reviewed" or not self.demo)
            and len(self.models) > 1
        )

    @property
    def reviewed(self):
        return (
            self.collaborative
            or not self.baseline
            and (
                self.coordination == "reviewed"
                or self.coordination == "auto"
                and self.demo
            )
        )

    @property
    def db(self):
        return self.home / "state.sqlite"

    @classmethod
    def read(cls, profile, init=False):
        base = Path(os.environ.get("NYX_HOME", Path.home() / ".nyx")).resolve()
        home = base / profile
        path = home / "config.toml"
        if init:
            home.mkdir(mode=0o700, parents=True, exist_ok=True)
            if not path.exists():
                with path.open("x", encoding="utf-8") as fp:
                    fp.write(
                        Path(__file__).with_name("defaults.toml").read_text("utf-8")
                    )
        if not path.exists():
            raise ValueError("Run nyx init for this profile first")
        return cls(home=home, profile=profile, **tomllib.loads(path.read_text("utf-8")))
