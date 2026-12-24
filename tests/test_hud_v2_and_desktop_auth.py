"""Tests for the redesigned HUD (/hud), unmodified brain mount (/brain), and desktop auth handoff."""

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest

from nyx.api import create_app

ORIGIN = "http://127.0.0.1:8765"
DESKTOP_CODE = "test-owner-desktop-access-code-12345"


class StubRuntime:
    def __init__(self) -> None:
        self.running = False
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    async def start(self) -> None:
        self.running = True

    async def close(self) -> None:
        self.running = False

    async def request(self, method: str, path: str, data: dict[str, Any]) -> dict[str, Any]:
        assert self.running
        self.calls.append((method, path, data))
        if path == "/status":
            return {"mode": "running", "revision": 1, "profile": "demo", "worker": "idle", "models": {}}
        return {"items": []}


@pytest.fixture
async def desktop_client():
    runtime = StubRuntime()
    app = create_app(runtime, DESKTOP_CODE, desktop_code=DESKTOP_CODE)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=ORIGIN,
            headers={"Origin": ORIGIN},
        ) as client,
    ):
        yield client, runtime


@pytest.fixture
async def cli_client():
    runtime = StubRuntime()
    app = create_app(runtime, "one-time-cli-code")
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=ORIGIN,
            headers={"Origin": ORIGIN},
        ) as client,
    ):
        yield client, runtime


async def test_hud_v2_static_and_safety(desktop_client):
    client, runtime = desktop_client
    page = await client.get("/hud")
    assert page.status_code == 200
    assert "frame-src 'self'" in page.headers["content-security-policy"]
    assert page.headers["x-frame-options"] == "DENY"
    assert page.headers["cache-control"] == "no-store"
    assert not re.search(r'(src|href)="https?://', page.text)

    css = await client.get("/hud/app.css")
    js = await client.get("/hud/app.js")
    ico = await client.get("/hud/nyx-icon.svg")
    assert css.status_code == 200 and css.headers["content-type"].startswith("text/css")
    assert js.status_code == 200 and js.headers["content-type"].startswith("text/javascript")
    assert ico.status_code == 200 and "svg" in ico.headers["content-type"]

    # Every DOM ID referenced via $("...") must exist and be unique.
    ids = re.findall(r'\bid="([^"]+)"', page.text)
    assert len(ids) == len(set(ids))
    assert set(re.findall(r'\$\("([^"]+)"\)', js.text)).issubset(ids)

    for danger in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert danger not in js.text
    assert not runtime.calls


def test_hud_v2_js_syntax():
    exe = shutil.which("node")
    if not exe:
        pytest.skip("Node is optional")
    source = Path(__file__).resolve().parents[1] / "src" / "nyx" / "hud_v2" / "app.js"
    subprocess.run([exe, "--check", str(source)], check=True, timeout=15)


async def test_brain_mount_serves_unmodified_assets_safely(desktop_client):
    client, _ = desktop_client
    page = await client.get("/brain/index.html")
    assert page.status_code == 200
    assert "frame-ancestors 'self'" in page.headers["content-security-policy"]
    assert page.headers["x-frame-options"] == "SAMEORIGIN"
    assert (await client.get("/brain/styles.css")).status_code == 200
    assert (await client.get("/brain/js/app.js")).status_code == 200
    assert (await client.get("/brain/vendor/three.min.js")).status_code == 200
    # Non-runtime files and traversal paths must be rejected.
    assert (await client.get("/brain/README.md")).status_code == 404
    assert (await client.get("/brain/screenshots/01_initial_build/01_hero.jpg")).status_code == 404
    assert (await client.get("/brain/../src/nyx/api.py")).status_code in (401, 404)
    assert (await client.get("/brain/%2e%2e/src/nyx/api.py")).status_code in (401, 404)


async def test_desktop_auth_handoff_single_use_and_isolation(desktop_client, cli_client):
    client, _ = desktop_client
    health = await client.get("/healthz")
    assert health.status_code == 200
    assert health.json() == {"service": "nyx", "version": "1.0", "desktop": True}

    # Wrong access code refused.
    assert (await client.post("/v1/desktop/handoff", json={"code": "wrong"})).status_code == 403
    # Valid access code returns ephemeral single-use ticket.
    handoff = await client.post("/v1/desktop/handoff", json={"code": DESKTOP_CODE})
    assert handoff.status_code == 200
    ticket = handoff.json()["ticket"]
    assert len(ticket) >= 24

    # Redeeming once yields session token + csrf; replaying fails.
    redeemed = await client.post("/v1/desktop/redeem", json={"ticket": ticket})
    assert redeemed.status_code == 200
    creds = redeemed.json()
    assert "token" in creds and "csrf" in creds
    assert (await client.post("/v1/desktop/redeem", json={"ticket": ticket})).status_code == 403

    # Bearer token works on /v1/status.
    st = await client.get("/v1/status", headers={"Authorization": "Bearer " + creds["token"]})
    assert st.status_code == 200

    # Desktop handoff is completely disabled on normal CLI serve apps.
    cli_c, _ = cli_client
    assert (await cli_c.get("/healthz")).json()["desktop"] is False
    assert (await cli_c.post("/v1/desktop/handoff", json={"code": DESKTOP_CODE})).status_code == 401
    assert (await cli_c.post("/v1/desktop/redeem", json={"ticket": ticket})).status_code == 401
