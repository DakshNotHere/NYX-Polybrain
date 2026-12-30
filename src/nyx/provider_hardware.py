"""Sample local resources and propose conservative Ollama limits."""

from __future__ import annotations

import csv
import os
import platform
import re
import subprocess
from pathlib import Path
from typing import Any

import psutil

MIB = 1024**2
GIB = 1024**3


def nvidia_cards() -> list[dict[str, Any]]:
    # Search fixed driver locations, never the repository or arbitrary PATH entries.
    command = (
        Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32" / "nvidia-smi.exe"
        if os.name == "nt"
        else Path("/usr/bin/nvidia-smi")
    )
    if not command.is_file():
        return []
    try:
        output = subprocess.run(
            [
                str(command),
                "--query-gpu=name,memory.total,memory.free,driver_version,utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
        return [
            {
                "name": name.strip(),
                "total": int(total) * MIB,
                "free": int(free) * MIB,
                "driver": driver.strip(),
                "utilization": int(usage) if usage.strip().isdigit() else None,
            }
            for name, total, free, driver, usage in csv.reader(output.splitlines())
        ]
    except (OSError, subprocess.SubprocessError, ValueError, csv.Error):
        return []


def hardware() -> dict[str, Any]:
    mem = psutil.virtual_memory()
    return {
        "system": platform.system(),
        "architecture": platform.machine(),
        "processor": platform.processor(),
        "cores": psutil.cpu_count(logical=False),
        "threads": psutil.cpu_count(),
        "ram": mem.total,
        "available": mem.available,
        "gpus": nvidia_cards(),
    }


def device_signature(machine: dict) -> list:
    return [[card["name"], card["total"], card["driver"]] for card in machine["gpus"]]


def limits_from_gguf(info: dict) -> tuple[int, int]:
    """Conservative FP16 key/value cache estimate, excluding model weights."""
    arch = info.get("general.architecture")

    def num(key):
        n = info.get(f"{arch}.{key}")
        return n if type(n) is int and n > 0 else 0

    head_dim = num("embedding_length") // max(1, num("attention.head_count"))
    width = (num("attention.key_length") or head_dim) + (
        num("attention.value_length") or head_dim
    )
    cache = 2 * width * num("block_count") * num("attention.head_count_kv")
    return num("context_length"), cache or 256 * 1024


def recommend(
    machine: dict,
    models: list[str],
    specs: dict[str, dict],
    context: int,
    *,
    serial: bool = False,
    max_parallel: int = 2,
) -> dict[str, Any]:
    """Estimate incremental memory. Reservations are planning bounds, not driver allocations."""
    # Credit currently resident approved weights once, not every model Ollama serves.
    gpu_credit = sum(s.get("resident_vram", 0) for s in specs.values())
    host_credit = sum(s.get("resident_ram", 0) for s in specs.values())
    free = min(machine["ram"], machine["available"] + host_credit)
    cpu = max(0, free - max(2 * GIB, machine["ram"] // 10))
    # Prefer one accelerator to avoid assuming efficient sharding.
    gpu: dict = max(machine["gpus"], key=lambda card: card["free"], default={})
    gpu_free = min(gpu.get("total", 0), gpu.get("free", 0) + gpu_credit)
    vram = max(0, gpu_free - max(1 * GIB, gpu.get("total", 0) // 10))
    reasons = []
    limits = {}
    contexts = {}
    offload = {}
    residency = {}
    blocked = {}
    for index, name in enumerate(models):
        if name not in specs:
            blocked[name] = "unavailable"
            continue
        spec = specs[name]
        size = spec["weights"]
        cache = spec["cache"]
        max_ctx = min(context, spec["context"])
        target = vram if vram > size + 512 * MIB + 2048 * cache else cpu + vram
        max_fit = (target - size - 512 * MIB) // cache
        allowed = min(max_ctx, max_fit)
        if allowed < min(context, 2048):
            blocked[name] = "capacity"
            reasons.append(f"{name} exceeds available memory with reserve")
            continue
        selected = max(min(2048, context), allowed // 512 * 512)
        contexts[name] = selected
        limits[name] = size + 512 * MIB + selected * cache
        # Let Ollama place partial layers. Explicit CPU mode protects a saturated accelerator.
        offload[name] = 0 if gpu and vram < 512 * MIB else None
        residency[name] = "10m" if index == 0 else "1m"

    # Prefer co-residency over a longer cache. Keep enough room for a relay step.
    if len(limits) > 1 and sum(limits.values()) > vram:
        target_ctx = min(contexts.values()) - 512
        while target_ctx >= 4096:
            trial = {
                m: specs[m]["weights"] + 512 * MIB + target_ctx * specs[m]["cache"]
                for m in limits
            }
            if sum(trial.values()) <= vram:
                limits = trial
                contexts = dict.fromkeys(limits, target_ctx)
                reasons.append(
                    "Shorter context preserves chat residency under background load."
                )
                break
            target_ctx -= 512
    pair = len(limits) > 1 and sum(limits.values()) <= vram
    if len(limits) > 1 and not pair:
        reasons.append("Shared VRAM is tight. Limit worker residency between calls.")
        for name in models[1:]:
            if name in residency:
                # A serial 14B worker runs multiple consecutive review stages.
                # Ollama can still evict it when loading a different model.
                residency[name] = (
                    "30s"
                    if serial and re.search(r":14b(?:-|$)", name, re.IGNORECASE)
                    else "0s"
                )

    if serial and max_parallel > 1 and models and models[0] in limits and gpu:
        # Reserve the speaker's full footprint first. Split only workers whose
        # remaining layers fit host memory with the same safety reserve.
        voice = models[0]
        speaker = specs[voice]
        footprint = limits[voice]
        # Hybrid attention can use far less KV memory than the GGUF upper
        # bound. Only credit a fully GPU-resident runner at adequate context.
        if (
            type(speaker.get("resident_context")) is int
            and speaker["resident_context"] >= contexts[voice]
            and speaker.get("resident_ram") == 0
            and speaker.get("resident_vram", 0) >= speaker["weights"]
        ):
            footprint = min(footprint, speaker["resident_vram"])
        spare = max(0, vram - footprint)
        host = max(0, cpu - max(0, footprint - vram))
        for name in models[1:]:
            if name not in limits or ":35b" in name.lower():
                continue
            size = limits[name]
            blocks = specs[name].get("blocks")
            if size > spare and type(blocks) is int and blocks > 0:
                layers = spare * blocks // size
                if size - size * layers // blocks <= host:
                    offload[name] = layers
                    reasons.append(
                        f"Reserve speech headroom by offloading {layers}/{blocks} worker layers for {name}."
                    )
                    size_on_gpu = size * layers // blocks
                    host -= size - size_on_gpu
                    spare -= size_on_gpu
                    continue
            spare = max(0, spare - size)

    parallel = (
        2
        if pair and not serial and max_parallel > 1 and (machine.get("cores") or 0) >= 4
        else 1
    )
    if parallel == 2:
        reasons.append(
            "Require a measured overlap trial before admitting simultaneous calls."
        )
    if not machine["gpus"]:
        reasons.append(
            "Unavailable GPU counters. Estimate using RAM and delegate placement to Ollama."
        )
    return {
        "context": min(contexts.values(), default=context),
        "contexts": contexts,
        "keep_alive": residency,
        "num_gpu": offload,
        "parallel": parallel,
        "slots": 1,
        "limits": limits,
        "reasons": reasons,
        "blocked": blocked,
        "usable_ram": cpu,
        "usable_vram": vram,
    }
