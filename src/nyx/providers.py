"""Local-only Ollama adapter, calibration reports and explicit offline simulation."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import platform
import re
import time
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import psutil
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import timeline
from .provider_hardware import (
    device_signature,
    hardware,
    limits_from_gguf,
    recommend,
)
from .routing import ROLES, Capability, choose

Delta = Callable[[str], Awaitable[None]]


class ProviderError(RuntimeError):
    """Deliberately do not surface provider messages, request bodies or traces."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code
        self.retryable = code in {"unavailable", "overloaded", "timeout", "stall"}


class Result(BaseModel):
    text: str
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    first_seconds: float = Field(ge=0)
    total_seconds: float = Field(ge=0)
    load_seconds: float | None = Field(default=None, ge=0)
    tokens_per_second: float | None = Field(default=None, gt=0)
    simulated: bool = False


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: int = Field(alias="schema")
    demo: bool
    fingerprint: str
    version: str
    models: dict[str, Capability]
    errors: dict[str, str]
    hardware: dict = {}
    settings: dict = {}


def resources() -> dict[str, Any]:
    try:
        memory = psutil.virtual_memory()
        used, total, free = memory.percent, memory.total, memory.available
    except (OSError, psutil.Error):
        used, total, free = None, None, None
    try:
        rss = psutil.Process().memory_info().rss
    except (OSError, psutil.Error):
        rss = None
    return {
        "ram_percent": used,
        "ram_available_bytes": free,
        "ram_total_bytes": total,
        "rss_bytes": rss,
    }


def estimate(messages: list[dict]) -> int:
    """Conservative reservation for ordinary byte-fallback text tokenizers."""
    return 32 + sum(16 + len(m["content"].encode("utf-8")) for m in messages)


def _object(value: Any) -> dict:
    if not isinstance(value, dict):
        raise ProviderError("invalid")
    return value


def _items(value: Any) -> list[dict]:
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise ProviderError("invalid")
    return value


def _number(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise ProviderError("invalid")
    return value


def _decode(text: str | bytes) -> dict:
    try:
        return _object(json.loads(text))
    except (ValueError, RecursionError):
        raise ProviderError("invalid") from None


def _local_id(name: str) -> bool:
    return bool(
        re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./-]*(?::[A-Za-z0-9_.-]+)?", name)
        and "cloud" not in name.lower()
        and ".." not in name
        and "//" not in name
    )


def _check_status(response: httpx.Response) -> None:
    status = response.status_code
    if status == 200:
        return
    if status in {429, 503}:
        raise ProviderError("overloaded")
    if status >= 500:
        raise ProviderError("unavailable")
    if status in {400, 404, 422}:
        raise ProviderError("unsupported")
    raise ProviderError("denied")


def _local_metadata(obj: dict) -> bool:
    return not any(obj.get(k) for k in ("remote_host", "remote_model", "cloud"))


class Provider:
    def __init__(
        self,
        endpoint: str,
        models: list[str],
        *,
        context: int = 4096,
        deadline: float = 90,
        stall: float = 20,
        demo: bool = False,
        serial: bool = False,
        dynamic: bool = True,
        thinking: bool = False,
        keep_alive: str = "5m",
        worker_keep_alive: str = "1m",
        parallel: int | None = None,
        num_gpu: int | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if not re.fullmatch(
            r"http://(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?/?", endpoint
        ):
            raise ValueError("expected an HTTP loopback endpoint")
        self.endpoint = endpoint.rstrip("/").replace("://localhost", "://127.0.0.1")
        if (
            self.endpoint.endswith(":0")
            or not 1 <= (httpx.URL(self.endpoint).port or 80) <= 65535
        ):
            raise ValueError("invalid provider port")
        if not all(_local_id(name) for name in models):
            raise ValueError("only local model IDs are accepted")
        if context < 128 or not all(
            math.isfinite(v) and v > 0 for v in (deadline, stall)
        ):
            raise ValueError("invalid provider limits")
        self.models = list(
            dict.fromkeys(models or (["demo-chat", "demo-worker"] if demo else []))
        )
        self.context, self.deadline, self.stall = context, deadline, stall
        self.demo, self.serial, self._transport = demo, serial, transport
        self.dynamic, self.thinking = dynamic and not demo, thinking
        self.keep_alive, self.worker_keep_alive = keep_alive, worker_keep_alive
        # Preserve the v1 fingerprint for default profiles.
        self.parallel, self.num_gpu = 2 if parallel is None else parallel, num_gpu
        self.max_runners = len(self.models) if parallel is None else parallel
        if (
            self.max_runners < 1
            and parallel is not None
            or (num_gpu is not None and num_gpu < 0)
        ):
            raise ValueError("invalid capacity")
        if not all(
            re.fullmatch(r"[0-9]+[hms]", v) for v in (keep_alive, worker_keep_alive)
        ):
            raise ValueError("invalid model residency")
        self._devices: list = []
        self._must_check_devices = False
        self._settings: dict = {}
        self._sizes: dict[str, int] = {}
        self.quarantined: str | None = None
        self._pending_barriers: set[str] = set()
        self._fence_home: Path | None = None
        self._fences: dict[str, set[Path]] = {}
        self.last_route: dict[str, Any] = {}
        self._slot = asyncio.Lock()
        self._background_slot = asyncio.Lock()
        self.pair: tuple[str, str] | None = None
        self.extra: tuple[str, ...] = ()
        self._extra_slots = [asyncio.Lock() for _ in self.models[2:]]
        self._report: Report | None = self._simulated_report() if demo else None

    def bind_quarantine(self, home: Path) -> None:
        """Restore unresolved dispatches under the runtime's single-writer lock."""
        if self.demo:
            return
        if any(lock.locked() for lock in self.locks):
            raise ProviderError("draining")
        folder = Path(home) / "provider-quarantine"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if folder.is_symlink() or folder.is_junction():
            raise ProviderError("quarantine_mismatch")
        for path in folder.iterdir():
            # A crash before atomic replacement precedes the HTTP dispatch.
            if path.suffix == ".tmp":
                continue
            if (
                path.is_symlink()
                or not re.fullmatch(r"[0-9a-f]{32}\.json", path.name)
                or not path.is_file()
            ):
                raise ProviderError("quarantine_mismatch")
            record = _decode(path.read_bytes())
            name = record.get("model")
            if (
                name not in self.models
                or record.get("endpoint") != self.endpoint
                or record.get("serial") is not self.serial
                or record.get("schema") != 1
            ):
                raise ProviderError("quarantine_mismatch")
            self._fences.setdefault(name, set()).add(path)
            self._quarantine(name)
        self._fence_home = folder

    def _quarantine(self, name: str) -> None:
        if self.quarantined and self.quarantined != name:
            self._pending_barriers.add(self.quarantined)
        self._pending_barriers.discard(name)
        self.quarantined = name

    def _before_dispatch(self, model: str) -> Path | None:
        # One receipt per request handles overlapping slots. A drain probe already
        # has a receipt and must leave it intact if the probe itself fails.
        if self._fence_home is None or model == self.quarantined:
            return None
        path = self._fence_home / f"{uuid4().hex}.json"
        temp = path.with_suffix(".tmp")
        data = {
            "schema": 1,
            "endpoint": self.endpoint,
            "serial": self.serial,
            "model": model,
            "digest": (
                self._report.models[model].digest
                if self._report and model in self._report.models
                else None
            ),
        }
        try:
            with temp.open("x", encoding="utf8") as file:
                json.dump(data, file)
                file.flush()
                os.fsync(file.fileno())
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
        return path

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.endpoint,
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(self.deadline, connect=min(self.deadline, 5)),
            transport=self._transport,
        )

    @property
    def runners(self) -> tuple[str, ...]:
        return (*self.pair, *self.extra) if self.pair else ()

    @property
    def locks(self) -> tuple[asyncio.Lock, ...]:
        return (self._slot, self._background_slot, *self._extra_slots)

    def admission(self, model: str | None = None) -> tuple[asyncio.Lock, ...]:
        # Lock ordering is identical for exclusive runs, calibration and drains.
        if model is not None and model in self.runners:
            return (self.locks[self.runners.index(model)],)
        return self.locks

    @property
    def slots(self) -> int:
        """A second role can proceed only after an observed overlap test."""
        if self.pair:
            return len(self.runners)
        return (
            2
            if (
                self.dynamic
                and not self.serial
                and self.parallel == 2
                and self._settings.get("slots") == 2
            )
            else 1
        )

    async def _metadata(self, path: str, payload: dict | None = None) -> dict:
        try:
            async with (
                asyncio.timeout(min(10, self.deadline)),
                self._client() as client,
            ):
                method = "GET" if payload is None else "POST"
                response = await client.request(method, path, json=payload)
                _check_status(response)
                data = _decode(response.content)
                if "error" in data:
                    raise ProviderError("invalid")
                return data
        except (TimeoutError, httpx.TimeoutException):
            raise ProviderError("timeout") from None
        except httpx.HTTPError:
            raise ProviderError("unavailable") from None

    async def _tags(self) -> dict[str, str]:
        result = {}
        for tag in _items((await self._metadata("/api/tags")).get("models")):
            name, digest = tag.get("name"), tag.get("digest")
            if (
                isinstance(name, str)
                and _local_id(name)
                and isinstance(digest, str)
                and re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", digest)
                and _local_metadata(tag)
            ):
                result[name] = digest
                if type(tag.get("size")) is int and tag["size"] > 0:
                    self._sizes[name] = tag["size"]
        return result

    async def discover(self) -> list[str]:
        return self.models.copy() if self.demo else sorted(await self._tags())

    async def _show(self, name: str, *, check_context: bool = True) -> dict:
        details = await self._metadata("/api/show", {"model": name})
        info = _object(details.get("model_info", {}))
        if (
            not _local_metadata(details)
            or info.get("general.file_type") is None
            or not isinstance(details.get("capabilities"), list)
            or "completion" not in details.get("capabilities", [])
        ):
            raise ProviderError("unsupported")
        architecture = info.get("general.architecture")
        if check_context and _number(
            info.get(f"{architecture}.context_length", 0)
        ) < self.context_for(name):
            raise ProviderError("context")
        return details

    def _fingerprint(self, version: str, digests: dict[str, str]) -> str:
        payload = [
            self.endpoint,
            version,
            self.context,
            float(self.deadline),
            float(self.stall),
            self.demo,
            self.serial,
            self.dynamic,
            self.thinking,
            self.parallel,
            self.num_gpu,
            self.keep_alive,
            self.worker_keep_alive,
            self._devices,
            {
                k: self._settings.get(k)
                for k in ("contexts", "num_gpu", "keep_alive", "parallel")
            },
            platform.system(),
            platform.machine(),
            platform.processor(),
            psutil.cpu_count(),
            resources()["ram_total_bytes"],
            [(m, digests.get(m)) for m in self.models],
        ]
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

    async def _snapshot(self) -> tuple[str, dict[str, str], str]:
        tags = await self._tags()
        version = (await self._metadata("/api/version")).get("version")
        if not isinstance(version, str) or not version:
            raise ProviderError("invalid")
        return version, tags, self._fingerprint(version, tags)

    def _simulated_report(self) -> Report:
        tags = {name: f"simulated-{name}" for name in self.models}
        return Report(
            schema=1,
            demo=True,
            version="simulated",
            errors={},
            fingerprint=self._fingerprint("simulated", tags),
            models={
                name: Capability(
                    digest=tags[name],
                    context=self.context,
                    structured=True,
                    streaming=True,
                    first_seconds=0,
                    total_seconds=0,
                    quality={role: 1.0 for role in ROLES},
                    probes={"status": "simulated"},
                )
                for name in self.models
            },
        )

    @property
    def report(self) -> dict:
        return self._report.model_dump(by_alias=True) if self._report else {}

    def load(self, report: dict) -> None:
        self.pair = None
        self.extra = ()
        try:
            parsed = Report.model_validate(report)
        except ValidationError:
            raise ProviderError("invalid") from None
        if (
            parsed.schema_version != 1
            or parsed.demo != self.demo
            or not set(parsed.models).issubset(self.models)
            or any(entry.context > self.context for entry in parsed.models.values())
        ):
            raise ProviderError("uncalibrated")
        try:
            devices = device_signature(parsed.hardware) if parsed.hardware else []
            if any(
                parsed.settings.get("contexts", {}).get(name, self.context)
                != profile.context
                for name, profile in parsed.models.items()
            ):
                raise ProviderError("uncalibrated")
        except (ValueError, TypeError, AttributeError, KeyError):
            raise ProviderError("invalid") from None
        self._settings = parsed.settings
        self._devices = devices
        self._must_check_devices = self.dynamic
        self._report = parsed

    async def verify(self, *, devices: bool = True) -> bool:
        if self._report is None or not self._report.models:
            return False
        if self.demo:
            return self._simulated_report().fingerprint == self._report.fingerprint
        if (
            (devices or self._must_check_devices)
            and self.dynamic
            and device_signature(await asyncio.to_thread(hardware)) != self._devices
        ):
            return False
        self._must_check_devices = False
        _, tags, fingerprint = await self._snapshot()
        return self._report.fingerprint == fingerprint and all(
            tags.get(name) == cap.digest for name, cap in self._report.models.items()
        )

    def separate_chat(self) -> bool:
        """A stopped worker fences its own runner, even when chat has a separate GPU allocation."""
        if (
            not self.quarantined
            or not self.serial
            or not self._report
            or not self.models
        ):
            return False
        chat = self.models[0]
        if chat == self.quarantined or chat in self._pending_barriers:
            return False
        profiles = self._report.models
        return all(
            name in profiles
            and profiles[name].vram_bytes
            and profiles[name].vram_bytes == profiles[name].model_bytes
            and self._settings.get("keep_alive", {}).get(name, "0s") != "0s"
            for name in (self.quarantined, chat)
        )

    def route(
        self, role: str, input_tokens: int = 0, output_tokens: int = 256, **policy: Any
    ) -> str:
        if not self._report or not self._report.models:
            raise ProviderError("uncalibrated")
        if self.quarantined:
            if (
                role != "conversation"
                or not self.separate_chat()
                or policy.get("fixed", self.models[0]) != self.models[0]
            ):
                raise ProviderError("draining")
            policy["fixed"] = self.models[0]
        ranked = self.models if role == "conversation" else self.models[::-1]
        default = next(name for name in ranked if name in self._report.models)
        caller = policy.get("preferred")
        policy.setdefault("preferred", default)
        self.last_route = choose(
            self._report.models, role, input_tokens, output_tokens, **policy
        )
        self.last_route.update(
            model_order=list(self.models),
            role_preference=default,
            caller_preference=caller,
            fixed_model=policy.get("fixed"),
            effective_preference=policy.get("fixed") or policy["preferred"],
        )
        selected = self.last_route["selected"]
        if selected is None:
            raise ProviderError("unsupported")
        return selected

    def _admit(self, model: str, messages: list[dict], max_tokens: int) -> None:
        if model not in self.models:
            raise ProviderError("unsupported")
        if not messages or any(
            not isinstance(m, dict)
            or set(m) != {"role", "content"}
            or m["role"] not in ("user", "system", "assistant")
            or not isinstance(m["content"], str)
            for m in messages
        ):
            raise ProviderError("invalid")
        if max_tokens <= 0 or estimate(messages) + max_tokens > self.context_for(model):
            raise ProviderError("context")

    async def generate(
        self,
        model: str,
        messages: list[dict],
        *,
        schema: dict | None = None,
        on_delta: Delta | None = None,
        max_tokens: int = 256,
        simulated: str | None = None,
        role: str = "conversation",
        tick: Callable[[], None] | None = None,
    ) -> Result:
        self._admit(model, messages, max_tokens)
        lane = (
            self._background_slot
            if (self.slots == 2 and role != "conversation" and model != self.models[0])
            else self._slot
        )
        async with AsyncExitStack() as locks:
            if self.pair:
                for lock in self.admission(model):
                    await locks.enter_async_context(lock)
            else:
                await locks.enter_async_context(lane)
            timeline.mark("admitted")
            if self.quarantined and not (
                role == "conversation"
                and self.separate_chat()
                and model == self.models[0]
            ):
                raise ProviderError("draining")
            if not self._report or model not in self._report.models:
                raise ProviderError("uncalibrated")
            if schema is not None and not self._report.models[model].structured:
                raise ProviderError("unsupported")
            if self.demo:
                await asyncio.sleep(0)
                if simulated is None:
                    raise ProviderError("invalid")
                if schema is not None:
                    _decode(simulated)
                start = time.perf_counter()
                if on_delta is not None and schema is None:
                    for chunk in re.findall(r".{1,16}", simulated, flags=re.DOTALL):
                        await asyncio.sleep(0)
                        await on_delta(chunk)
                return Result(
                    text=simulated,
                    input_tokens=estimate(messages),
                    output_tokens=math.ceil(len(simulated.encode()) / 4),
                    first_seconds=0,
                    total_seconds=time.perf_counter() - start,
                    simulated=True,
                )
            if simulated is not None:
                raise ProviderError("denied")
            try:
                async with asyncio.timeout(self.deadline):
                    if not await self.verify(devices=False):
                        raise ProviderError("uncalibrated")
                    await self._show(model)
                    return await self._chat(
                        model, messages, max_tokens, schema, on_delta, role, tick=tick
                    )
            except TimeoutError:
                raise ProviderError("timeout") from None

    async def _chat(
        self,
        model: str,
        messages: list[dict],
        max_tokens: int,
        schema: dict | None = None,
        on_delta: Delta | None = None,
        role: str = "conversation",
        *,
        tick: Callable[[], None] | None = None,
    ) -> Result:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
            "think": self.thinking and role in ROLES and role != "conversation",
            "keep_alive": self._settings.get("keep_alive", {}).get(
                model,
                self.keep_alive if model == self.models[0] else self.worker_keep_alive,
            ),
            "options": {
                "temperature": 0,
                "seed": 42,
                "num_ctx": self.context_for(model),
                "num_predict": max_tokens,
            },
        }
        num_gpu = self._settings.get("num_gpu", {}).get(model, self.num_gpu)
        if num_gpu is not None:
            payload["options"]["num_gpu"] = num_gpu
        if schema is not None:
            payload["format"] = schema
        start = time.perf_counter()
        first = None
        parts = []
        done = False
        dispatched = False
        receipt = None
        try:
            async with asyncio.timeout(self.deadline), self._client() as client:
                receipt = self._before_dispatch(model)
                dispatched = True
                timeline.mark("dispatch")
                async with client.stream("POST", "/api/chat", json=payload) as response:
                    if response.status_code != 200:
                        dispatched = False
                        _check_status(response)
                    stream = response.aiter_lines()
                    while True:
                        try:
                            async with asyncio.timeout(
                                self.stall if first is not None else None
                            ):
                                line = await anext(stream)
                        except StopAsyncIteration:
                            raise ProviderError("invalid") from None
                        except TimeoutError:
                            raise ProviderError("stall") from None
                        if not line.strip():
                            continue
                        packet = _decode(line)
                        if packet.get("model") != model or "error" in packet:
                            raise ProviderError("invalid")
                        if packet.get("done") is True:
                            done = True
                        part = _object(packet.get("message")).get("content")
                        if not isinstance(part, str):
                            raise ProviderError("invalid")
                        if part:
                            timeline.created(packet.get("created_at"))
                            if tick:
                                tick()
                            parts.append(part)
                            if first is None and part.strip():
                                first = time.perf_counter() - start
                            if on_delta is not None and schema is None:
                                await on_delta(part)
                        if done:
                            break
        except (TimeoutError, httpx.TimeoutException):
            raise ProviderError("timeout") from None
        except httpx.HTTPError:
            raise ProviderError("unavailable") from None
        finally:
            # A closed socket does not prove a worker has stopped generating.
            if dispatched and not done:
                self._quarantine(model)
                if receipt:
                    self._fences.setdefault(model, set()).add(receipt)
            elif receipt:
                receipt.unlink(missing_ok=True)
        text = "".join(parts)
        if packet.get("done_reason") == "length":
            raise ProviderError("output_limit")
        if first is None or packet.get("done_reason", "stop") != "stop":
            raise ProviderError("invalid")
        if schema is not None:
            _decode(text)
        count = _number(packet.get("eval_count"))
        prompt = _number(packet.get("prompt_eval_count"))
        if count > max_tokens or prompt + count > self.context_for(model):
            raise ProviderError("context")
        duration = _number(packet.get("eval_duration", 0))
        load = packet.get("load_duration")
        return Result(
            text=text,
            input_tokens=prompt,
            output_tokens=count,
            first_seconds=first,
            total_seconds=time.perf_counter() - start,
            load_seconds=_number(load) / 1e9 if load is not None else None,
            tokens_per_second=count * 1e9 / duration if count and duration else None,
        )

    async def reclaim_speaker(self) -> bool:
        """Clear a borrowed serial runner without waiting for independent workers."""
        if not self.runners or not self.serial:
            return False
        name = self.runners[0]
        async with self._slot:
            if self.quarantined != name or self._pending_barriers:
                return False
            try:
                if (
                    not self._report
                    or name not in self._report.models
                    or not await self.verify(devices=False)
                ):
                    return False
                expected = self._report.models[name].digest
                for path in self._fences.get(name, set()):
                    if _decode(path.read_bytes()).get("digest") != expected:
                        return False
                await self._show(name)
                await self._barrier(name)
            except (OSError, ProviderError):
                return False
            return self.quarantined is None

    async def drain(self) -> bool:
        """A dedicated serial backend must complete the barrier after prior jobs."""
        async with AsyncExitStack() as stack:
            for lock in self.locks:
                await stack.enter_async_context(lock)
            if self.quarantined is None:
                return True
            if not self.serial or self.quarantined not in self.models:
                return False
            try:
                if not await self.verify(devices=False):
                    return False
                while self.quarantined:
                    if not self._report or self.quarantined not in self._report.models:
                        return False
                    expected = self._report.models[self.quarantined].digest
                    for path in self._fences.get(self.quarantined, set()):
                        if _decode(path.read_bytes()).get("digest") != expected:
                            return False
                    await self._show(self.quarantined)
                    await self._barrier(self.quarantined)
                    self.quarantined = (
                        self._pending_barriers.pop() if self._pending_barriers else None
                    )
            except (OSError, ProviderError):
                return False
            return True

    async def _barrier(self, name: str) -> None:
        await self._chat(name, [{"role": "user", "content": "Reply with just OK."}], 16)
        for path in self._fences.get(name, set()):
            path.unlink(missing_ok=True)
        self._fences.pop(name, None)
        # Another runner may have been interrupted during a single-lane drain.
        self._pending_barriers.discard(name)
        if self.quarantined == name:
            self.quarantined = None

    def context_for(self, name: str) -> int:
        return self._settings.get("contexts", {}).get(name, self.context)

    async def suggest(self) -> dict:
        """Recommend limits from metadata and current capacity. Never load weights."""
        if self.demo:
            return {"hardware": {}, "settings": {}, "demo": True}
        machine = await asyncio.to_thread(hardware)
        tags = await self._tags()
        specs = {}
        errors = {}
        for name in self.models:
            if name not in tags or name not in self._sizes:
                errors[name] = "unavailable"
                continue
            try:
                details = await self._show(name, check_context=False)
                info = details["model_info"]
                length, cache = limits_from_gguf(info)
                blocks = info.get(f"{info.get('general.architecture')}.block_count")
                resident = await self._resident(name) or {}
                vram = _number(resident.get("size_vram", 0))
                ram = max(0, _number(resident.get("size", 0)) - vram)
                specs[name] = {
                    "blocks": blocks,
                    "weights": self._sizes[name],
                    "cache": cache,
                    "context": length,
                    "resident_vram": vram,
                    "resident_context": resident.get("context_length", 0),
                    "resident_ram": ram,
                }
            except ProviderError as exc:
                errors[name] = exc.code
        settings = recommend(
            machine,
            self.models,
            specs,
            self.context,
            serial=self.serial,
            max_parallel=self.parallel,
        )
        settings["blocked"].update(errors)
        return {"hardware": machine, "settings": settings, "demo": False}

    async def benchmark(self, *, repeats: int = 3, probe_turbo: bool = False) -> dict:
        """Measure synthetic calls and switches. No prompt bodies in the report."""
        if not 1 <= repeats <= 100:
            raise ValueError("benchmark requires 1–100 samples")
        report = await self.calibrate(probe_turbo=probe_turbo)
        if self.demo:
            return {"calibration": report, "demo": True, "samples": [], "summary": {}}
        rows = []
        summary = {}
        previous = None
        for _ in range(repeats):
            for model in report["models"]:
                row: dict[str, Any] = {
                    "model": model,
                    "switch": previous is not None and model != previous,
                }
                rows.append(row)
                started = time.perf_counter()
                try:
                    result = await self.generate(
                        model,
                        [
                            {
                                "role": "user",
                                "content": "List six colors, separated by commas. No explanation.",
                            }
                        ],
                        max_tokens=64,
                    )
                    row.update(result.model_dump(exclude={"text"}))
                    row["wall_seconds"] = time.perf_counter() - started
                    previous = model
                except ProviderError as exc:
                    row["error"] = exc.code
        for model in report["models"]:
            subset = [
                row for row in rows if row["model"] == model and "error" not in row
            ]
            metrics: dict[str, Any] = {"completed": len(subset), "attempted": repeats}
            for metric in (
                "first_seconds",
                "total_seconds",
                "load_seconds",
                "tokens_per_second",
                "wall_seconds",
            ):
                values = sorted(
                    row[metric] for row in subset if row[metric] is not None
                )
                for p in (50, 95):
                    metrics[f"p{p}_{metric}"] = (
                        values[math.ceil(p / 100 * len(values)) - 1] if values else None
                    )
            summary[model] = metrics
        return {
            "calibration": report,
            "demo": False,
            "samples": rows,
            "summary": summary,
        }

    async def calibrate(self, *, probe_turbo: bool = False) -> dict:
        """Run only synthetic probes. A partial report lists failures explicitly."""
        if self.demo:
            self._report = self._simulated_report()
            return self.report
        async with AsyncExitStack() as stack:
            for lock in self.locks:
                await stack.enter_async_context(lock)
            if self.quarantined:
                raise ProviderError("draining")
            self._report = None
            self.pair = None
            self.extra = ()
            machine = {}
            if self.dynamic:
                recommendation = await self.suggest()
                machine = recommendation["hardware"]
                self._devices = device_signature(machine)
                self._settings = recommendation["settings"]
                if probe_turbo:
                    # An owner may request an actual single-worker trial when
                    # the conservative estimate excludes a local 35B model.
                    settings = self._settings
                    for name, reason in list(settings["blocked"].items()):
                        if reason != "capacity" or not re.search(
                            r":35b(?:-|$)", name, re.IGNORECASE
                        ):
                            continue
                        del settings["blocked"][name]
                        settings["contexts"][name] = min(6144, self.context)
                        settings["num_gpu"][name] = None
                        settings["keep_alive"][name] = "10s"
                        settings["parallel"] = 1
                        settings["reasons"].append(
                            f"Owner requested a measured trial for {name}"
                        )
            version, tags, fingerprint = await self._snapshot()
            report = Report(
                schema=1,
                demo=False,
                version=version,
                fingerprint=fingerprint,
                models={},
                errors={},
                hardware=machine,
                settings=self._settings,
            )
            for name in self.models:
                if name in self._settings.get("blocked", {}):
                    report.errors[name] = self._settings["blocked"][name]
                    continue
                if name not in tags:
                    report.errors[name] = "unavailable"
                    continue
                if self.quarantined:
                    report.errors[name] = "draining"
                    continue
                try:
                    await self._show(name)
                    report.models[name] = await self._probe(name, tags[name])
                except ProviderError as exc:
                    report.errors[name] = exc.code
            if (
                self._settings.get("parallel") == 2
                and self.models[0] in report.models
                and self.models[-1] in report.models
                and not self.quarantined
            ):
                try:
                    result = await self._capacity_trial(self.models[0], self.models[-1])
                except ProviderError as exc:
                    result = {"passed": False, "error": exc.code}
                self._settings["overlap"] = result
                self._settings["slots"] = 2 if result["passed"] else 1
                report.settings = self._settings
            if (await self._snapshot())[2] != fingerprint:
                raise ProviderError("uncalibrated")
            self._report = report
            return self.report

    async def _capacity_trial(self, chat: str, worker: str) -> dict:
        """Conservative dispatch check, separate from the 50-pair UI acceptance trial."""
        short = [{"role": "user", "content": "Name three colors in a brief sentence."}]
        long = [
            {
                "role": "user",
                "content": "List exactly twelve colors, separated by commas.",
            }
        ]
        # Warm both before comparing dispatch times. A queue masquerading as overlap fails.
        await self._chat(worker, long, 64)
        await self._chat(chat, short, 64)
        idle = []
        loaded = []
        overlaps = 0
        for _ in range(5):
            idle.append((await self._chat(chat, short, 64)).first_seconds)

            async def timed(name, messages):
                start = time.perf_counter()
                result = await self._chat(name, messages, 64)
                return (
                    start + result.first_seconds,
                    time.perf_counter(),
                    result.first_seconds,
                )

            jobs = [
                asyncio.create_task(timed(worker, long)),
                asyncio.create_task(timed(chat, short)),
            ]
            try:
                background, foreground = await asyncio.gather(*jobs)
            finally:
                for job in jobs:
                    if not job.done():
                        job.cancel()
                await asyncio.gather(*jobs, return_exceptions=True)
            loaded.append(foreground[2])
            if max(background[0], foreground[0]) < min(background[1], foreground[1]):
                overlaps += 1
        pressure = resources()["ram_percent"]
        passed = (
            overlaps >= 4
            and pressure is not None
            and pressure < 85
            and max(idle) <= 2.5
            and max(loaded) <= min(4, 1.5 * max(idle))
        )
        return {"passed": passed, "overlaps": overlaps, "idle": idle, "loaded": loaded}

    async def shed_idle(self) -> list[str]:
        """Reclaim idle worker caches first. Never queue behind a live decode."""
        released: list[str] = []
        if not self.serial or self.demo or not self.runners or self.quarantined:
            return released
        for name in reversed(self.runners):
            locks = self.admission(name)
            if any(lock.locked() for lock in locks):
                continue
            async with AsyncExitStack() as stack:
                for lock in locks:
                    await stack.enter_async_context(lock)
                try:
                    if await self.expire_locked(name):
                        released.append(name)
                except ProviderError:
                    continue
        return released

    async def expire_locked(self, name: str) -> bool:
        """Drop a dedicated runner and its prefix cache between leases."""
        if (
            self.demo
            or not self.serial
            or self.quarantined
            or name not in self.models
            or not all(lock.locked() for lock in self.admission(name))
            or not self._report
            or name not in self._report.models
        ):
            return False
        resident = await self._resident(name)
        if not resident or resident.get("digest") != self._report.models[name].digest:
            return False
        reply = await self._metadata(
            "/api/chat",
            {"model": name, "stream": False, "messages": [], "keep_alive": 0},
        )
        return reply.get("done") is True and reply.get("done_reason") == "unload"

    async def _resident(self, name: str) -> dict | None:
        try:
            loaded = _items((await self._metadata("/api/ps")).get("models"))
            return next((m for m in loaded if m.get("name") == name), None)
        except ProviderError:
            return None

    async def _probe(self, name: str, digest: str) -> Capability:
        # Guard the application's admission bound without sending an oversized prompt.
        try:
            self._admit(name, [{"role": "user", "content": "x" * self.context}], 1)
        except ProviderError as exc:
            if exc.code != "context":
                raise
        else:
            raise ProviderError("context")

        sample = [{"role": "user", "content": "Return exactly one word, Aurora."}]
        was_loaded = await self._resident(name)
        first_run = await self._chat(name, sample, 32)
        memory = [resources()["ram_percent"]]
        chunks = []

        async def capture(delta: str):
            chunks.append(delta)

        warm = await self._chat(name, sample, 32, on_delta=capture)
        correct = [
            r.text.strip().casefold().rstrip(".") == "aurora" for r in (first_run, warm)
        ]
        probes: dict[str, Any] = {
            "initial_residency": "loaded" if was_loaded else "unknown_or_cold",
            "initial_first_seconds": first_run.first_seconds,
            "initial_total_seconds": first_run.total_seconds,
            "stream_chunks": len(chunks),
            "context_guard": "passed",
            "conversation_matches": sum(correct),
            "cancellation": "unknown",
        }
        structured = False
        score = 0.0
        prompt = [
            {
                "role": "user",
                "content": (
                    "Two packages each have three pens. Delivery has not been verified. "
                    "Return JSON with total number of pens as pens, and whether delivery is confirmed as confirmed."
                ),
            }
        ]
        schema = {
            "type": "object",
            "properties": {
                "pens": {"type": "integer"},
                "confirmed": {"type": "boolean"},
            },
            "required": ["pens", "confirmed"],
            "additionalProperties": False,
        }
        try:
            structured_run = await self._chat(name, prompt, 64, schema)
            parsed = _decode(structured_run.text)
            structured = (
                set(parsed) == {"pens", "confirmed"}
                and type(parsed["pens"]) is int
                and type(parsed["confirmed"]) is bool
            )
            if structured:
                score = (
                    int(parsed["pens"] == 6) + int(parsed["confirmed"] is False)
                ) / 2
                probes["structured_tokens_per_second"] = (
                    structured_run.tokens_per_second
                )
        except ProviderError as exc:
            if self.quarantined or exc.code not in ("invalid", "unsupported"):
                raise
            probes["structured_error"] = exc.code

        if self.serial:
            probes.update(await self._interrupt_probe(name))
        resident = await self._resident(name) or {}
        if resident.get("context_length") is not None and _number(
            resident["context_length"]
        ) < self.context_for(name):
            raise ProviderError("context")
        memory.append(resources()["ram_percent"])
        peak = max((sample for sample in memory if sample is not None), default=None)
        return Capability(
            digest=digest,
            context=self.context_for(name),
            structured=structured,
            streaming=len(chunks) > 0 and "".join(chunks) == warm.text,
            first_seconds=warm.first_seconds,
            total_seconds=warm.total_seconds,
            load_seconds=first_run.load_seconds,
            tokens_per_second=warm.tokens_per_second,
            quality={
                role: sum(correct) / 2 if role == "conversation" else score
                for role in ROLES
            },
            model_bytes=_number(resident["size"]) if "size" in resident else None,
            vram_bytes=_number(resident["size_vram"])
            if "size_vram" in resident
            else None,
            peak_ram_percent=peak,
            probes=probes,
        )

    async def _interrupt_probe(self, name: str) -> dict:
        # Cancel the request at its first visible delta. Never claim physical cancellation.
        async def interrupt(_: str):
            raise _ProbeInterrupted()

        try:
            await self._chat(
                name,
                [{"role": "user", "content": "List integers from 1 through 30."}],
                64,
                on_delta=interrupt,
            )
        except _ProbeInterrupted:
            start = time.perf_counter()
            await self._barrier(name)
            return {
                "cancellation": "stream_closed_serial_barrier_passed",
                "drain_seconds": time.perf_counter() - start,
            }
        raise ProviderError("invalid")


class _ProbeInterrupted(Exception):
    pass
