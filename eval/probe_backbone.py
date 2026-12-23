"""Independent minimal, sequential Ollama load and throughput check. Synthetic text only."""

import json
import sys
import time

import httpx

from nyx.core import Settings
from nyx.provider_hardware import hardware
from nyx.runtime import adapter

cfg = Settings.read("live")
provider = adapter(cfg)
name = sys.argv[1]
if name not in provider.models:
    raise ValueError("model not configured")
report = {
    "model": name,
    "before": hardware(),
    "samples": [],
    "context": 2048,
    "thinking": False,
}
with httpx.Client(base_url=provider.endpoint, trust_env=False, timeout=120) as client:
    desc = client.post("/api/show", json={"model": name}).json()
    if desc.get("remote_host") or desc.get("remote_model") or desc.get("cloud"):
        raise ValueError
    report["details"] = desc["details"]
    for _ in range(3):
        start = time.monotonic()
        sample = {}
        report["samples"].append(sample)
        try:
            with client.stream(
                "POST",
                "/api/chat",
                json={
                    "model": name,
                    "messages": [
                        {
                            "role": "user",
                            "content": "List six colors separated by commas.",
                        }
                    ],
                    "options": {"num_ctx": 2048, "num_predict": 32, "temperature": 0},
                    "think": False,
                    "keep_alive": "15s",
                    "stream": True,
                },
            ) as response:
                if response.status_code != 200:
                    sample["status"] = response.status_code
                    sample["error"] = json.loads(response.read()).get(
                        "error", "unknown"
                    )[:300]
                    break
                for line in response.iter_lines():
                    packet = json.loads(line)
                    if packet.get("message", {}).get("content", "").strip():
                        sample.setdefault("first_seconds", time.monotonic() - start)
                    if packet.get("done"):
                        sample.update(
                            {
                                k: packet.get(k)
                                for k in (
                                    "done_reason",
                                    "load_duration",
                                    "eval_count",
                                    "eval_duration",
                                )
                            }
                        )
            sample["residency"] = [
                {
                    k: m.get(k)
                    for k in ("name", "digest", "size", "size_vram", "context_length")
                }
                for m in client.get("/api/ps").json()["models"]
            ]
        except httpx.HTTPError as exc:
            sample["error"] = type(exc).__name__
            break
        finally:
            sample["total_seconds"] = time.monotonic() - start
print(json.dumps(report, indent=2))
