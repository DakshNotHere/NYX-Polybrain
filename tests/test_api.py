"""Loopback transport contracts, independent of model availability."""

import asyncio
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest

from nyx.api import create_app

ORIGIN = "http://127.0.0.1:8765"
PAIR = {"code": "synthetic-code"}
TURN = {"request_id": "one", "session": "main", "text": "hello"}
SECRET = "CANARY-private-material"


class Port:
    def __init__(self):
        self.running = False
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.fault: Exception | None = None

    async def start(self):
        self.running = True

    async def close(self):
        self.running = False

    async def request(self, method, path, data):
        assert self.running
        self.calls.append((method, path, data))
        if self.fault:
            raise self.fault
        if path == "/events":
            return {
                "items": [
                    {"id": 1, "type": "delta", "data": {"text": "test\nid: 999"}},
                    {"id": 3, "type": "final", "data": {"id": "123"}},
                ]
            }
        return {"items": []}


@pytest.fixture
async def local():
    runtime = Port()
    app = create_app(runtime, PAIR["code"])
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=ORIGIN,
            headers={"Origin": ORIGIN},
        ) as client,
    ):
        yield client, runtime
    assert not runtime.running


@pytest.fixture
async def owner(local):
    client, runtime = local
    credentials = (await client.post("/v1/pair", json=PAIR)).json()
    client.headers.update(
        {
            "Authorization": "Bearer " + credentials["token"],
            "X-Nyx-CSRF": credentials["csrf"],
        }
    )
    return client, runtime


async def test_static_hud(local):
    client, runtime = local
    assert (await client.get("/")).content == (await client.get("/hud")).content
    page = await client.get("/classic")
    assert page.status_code == 200
    assert page.headers["cache-control"] == "no-store"
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert page.headers["x-frame-options"] == "DENY"
    assert not page.headers.get("access-control-allow-origin")
    assert not re.search(r'(src|href)="https?://', page.text)
    css = await client.get("/app.css")
    js = await client.get("/app.js")
    assert css.headers["content-type"].startswith("text/css")
    assert js.headers["content-type"].startswith("text/javascript")
    ids = re.findall(r'\bid="([^"]+)"', page.text)
    assert len(ids) == len(set(ids))
    assert set(re.findall(r'\$\("([^"]+)"\)', js.text)).issubset(ids)
    for danger in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
    ):
        assert danger not in js.text
    for marker in (
        "Demo · simulated",
        "Live · local",
        "X-Nyx-CSRF",
        "request_id",
        "events?cursor=",
    ):
        assert marker in js.text
    assert not runtime.calls


def test_js_syntax():
    exe = shutil.which("node")
    if not exe:
        pytest.skip("Node is optional for local HUD development")
    source = Path(__file__).resolve().parents[1] / "src" / "nyx" / "hud" / "app.js"
    subprocess.run([exe, "--check", str(source)], check=True, timeout=15)


async def test_one_time_pairing(local):
    client, runtime = local
    for path in (
        "status",
        "turns",
        "events?once=true",
        "sources/file",
        "profiles",
        "intentions",
    ):
        assert (await client.get("/v1/" + path)).status_code == 401
    assert (await client.post("/v1/pair", json={"code": "bad"})).status_code == 403
    attempts = await asyncio.gather(
        *(client.post("/v1/pair", json=PAIR) for _ in range(5))
    )
    assert sorted(r.status_code for r in attempts) == [200, 403, 403, 403, 403]
    assert not runtime.calls


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "null"},
        {"Origin": "https://example.org"},
        {"Origin": "http://127.0.0.1:1212"},
        {"Host": "example.org"},
        {"Host": "127.0.0.1:8000", "Origin": "http://127.0.0.1:8000"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"Host": "127.0.0.1.evil:8765"},
        {"Host": "127.0.0.1@evil"},
        {"X-Nyx-CSRF": ""},
        {"X-Nyx-CSRF": "incorrect"},
    ],
)
async def test_reject_remote_or_missing_csrf(owner, headers):
    client, runtime = owner
    result = await client.post("/v1/turns", json=TURN, headers=headers)
    assert result.status_code == 403
    assert not runtime.calls


async def test_missing_origin_token_and_invalid_media(owner):
    client, runtime = owner
    assert (
        await client.post(
            "/v1/turns", json=TURN, headers={"Authorization": "Bearer other"}
        )
    ).status_code == 401
    assert (await client.post("/v1/turns", content=b"junk")).status_code == 422
    assert (await client.post("/v1/turns?token=x", json=TURN)).status_code == 422
    assert (
        await client.get("/v1/status", headers={"Authorization": "Bearer bad"})
    ).status_code == 401
    del client.headers["Origin"]
    assert (await client.post("/v1/turns", json=TURN)).status_code == 403
    assert not runtime.calls


@pytest.mark.parametrize(
    "payload",
    [
        {"text": "x" * 16001},
        {"text": "x" * 131073},
        {"text": "  "},
        {"text": 7},
        {"session": "../private"},
        {"role": "system"},
        {"arguments": SECRET},
        {"request_id": ""},
        {"request_id": "A" * 129},
    ],
)
async def test_invalid_body(owner, payload):
    client, runtime = owner
    result = await client.post("/v1/turns", json=TURN | payload)
    assert result.status_code == 422
    assert SECRET not in result.text
    assert len(result.content) < 300
    assert not runtime.calls


@pytest.mark.parametrize(
    "path",
    [
        "turns?offset=-1",
        "turns?limit=101",
        "runs?offset=999999999999",
        "runs?fields=secret",
        "events?once=true&cursor=-1",
        "events?once=true&cursor=999999999999999999999999",
        "sources/bad%20path",
    ],
)
async def test_bad_params(owner, path):
    client, runtime = owner
    assert (await client.get("/v1/" + path)).status_code == 422
    assert not runtime.calls


async def test_schema_and_delegation(owner):
    client, runtime = owner
    assert (await client.get("/v1/turns")).status_code == 200
    assert runtime.calls[-1] == (
        "GET",
        "/turns",
        {"session": "main", "limit": 50, "offset": 0},
    )
    for path in (
        "runs",
        "profiles",
        "actions",
        "intentions",
        "findings",
        "deliveries",
        "memories",
        "reviews",
        "checkpoints",
    ):
        assert (
            await client.get("/v1/" + path + "?limit=1&offset=2")
        ).status_code == 200
        assert runtime.calls[-1] == ("GET", "/" + path, {"limit": 1, "offset": 2})
    for _ in range(2):
        reply = await client.post("/v1/turns", json=TURN)
        assert reply.status_code == 202
        assert reply.headers["x-request-id"] == TURN["request_id"]
        # Preserve request ID on retry for the durable idempotency ledger.
        assert runtime.calls[-1] == ("POST", "/turns", TURN)
    body = {"request_id": "request", "revision": 1, "action": "reprioritize"}
    for priority in (None, -1, 11, "5"):
        assert (
            await client.patch("/v1/intentions/i", json=body | {"priority": priority})
        ).status_code == 422
    assert (
        await client.patch("/v1/intentions/i", json=body | {"priority": 5})
    ).status_code == 200
    assert runtime.calls[-1] == ("PATCH", "/intentions/i", body | {"priority": 5})
    assert (
        await client.post("/v1/controls", json=body | {"action": "pause"})
    ).status_code == 202
    for kind, msg in [("forget", {}), ("correct", {"text": "fixed"})]:
        payload = {"request_id": "abc", **msg}
        path = "/memories/m/" + kind
        assert (await client.post("/v1" + path, json=payload)).status_code == 200
        assert runtime.calls[-1] == ("POST", path, {**payload, "preview": True})
    for path in ("deliveries/d/ack", "profiles/p/activate"):
        assert (
            await client.post("/v1/" + path, json={"request_id": "abc"})
        ).status_code == 200
    assert (
        await client.post("/v1/profiles", json={"request_id": "abc", "profile": {}})
    ).status_code == 422
    assert (await client.get("/v1/unregistered")).status_code == 404


async def test_sse_replay_and_gap(owner):
    client, runtime = owner
    path = "/v1/events?once=true"
    result = await client.get(path)
    assert result.headers["content-type"].startswith("text/event-stream")
    assert result.text.startswith("id: 1\n")
    assert "\nid: 999" not in result.text
    assert "event: snapshot" in result.text
    replay = await client.get(path + "&cursor=0", headers={"Last-Event-ID": "1"})
    assert runtime.calls[-1] == ("GET", "/events", {"cursor": 1})
    assert "id: 1\n" not in replay.text and "id: 3\n" in replay.text
    assert not (await client.get(path + "&cursor=3")).content
    assert (await client.get(path, headers={"Last-Event-ID": "bad"})).status_code == 422


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (PermissionError, 403),
        (LookupError, 404),
        (RuntimeError, 409),
        (ValueError, 422),
        (ConnectionError, 503),
        (Exception, 503),
    ],
)
async def test_fault_mapping(owner, error, status):
    client, runtime = owner
    runtime.fault = error(SECRET)
    result = await client.post("/v1/turns", json=TURN)
    assert result.status_code == status
    assert SECRET not in result.text
    assert result.json()["request_id"] == "one"
    assert result.json()["retryable"] == (status in (409, 503))
