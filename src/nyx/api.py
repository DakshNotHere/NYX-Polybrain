"""Loopback-only browser boundary for NYX."""

import asyncio
import json
import re
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol
from uuid import uuid4

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    StreamingResponse,
)
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from starlette.exceptions import HTTPException

HUD = Path(__file__).with_name("hud")
HUD_V2 = Path(__file__).with_name("hud_v2")
BRAIN_DIR = Path(__file__).with_name("brain")
if not BRAIN_DIR.is_dir():
    BRAIN_DIR = Path(__file__).resolve().parents[2] / "UI by User"
STATIC_TYPES = {
    ".html": "text/html",
    ".js": "text/javascript",
    ".css": "text/css",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".png": "image/png",
}
HUD_CSP = (
    "default-src 'none'; style-src 'self'; script-src 'self'; "
    "connect-src 'self'; frame-src 'self'; img-src 'self' data:; "
    "base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
)
BRAIN_CSP = (
    "default-src 'none'; style-src 'self'; script-src 'self'; "
    "connect-src 'self'; img-src 'self' data:; "
    "base-uri 'none'; frame-ancestors 'self'; form-action 'none'"
)
CLASSIC_CSP = (
    "default-src 'none'; style-src 'self'; script-src 'self'; "
    "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
)
Record = dict[str, Any]
Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:-]{1,128}$")]
Text = Annotated[
    str, StringConstraints(min_length=1, max_length=16000, strip_whitespace=True)
]
Origin = re.compile(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::([0-9]{1,5}))?")


class RuntimePort(Protocol):
    async def start(self) -> None: ...
    async def close(self) -> None: ...
    async def request(self, method: str, path: str, data: Record) -> Record: ...


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Pair(Payload):
    code: Annotated[str, StringConstraints(min_length=1, max_length=512)]


class Ticket(Payload):
    ticket: Annotated[str, StringConstraints(min_length=1, max_length=256)]


class Mutation(Payload):
    request_id: Identifier


class Turn(Mutation):
    session: Identifier = "main"
    text: Text
    tone: Literal["brief", "playful", "formal"] | None = None


class Control(Mutation):
    revision: int = Field(ge=0)
    action: Literal["pause", "resume", "stop"]


class Purge(Mutation):
    session: Identifier
    last_turn: Identifier


class Analyze(Mutation):
    id: Identifier
    revision: int = Field(ge=0)
    sessions: list[Identifier] = Field(max_length=4)


class Turbo(Mutation):
    enabled: bool
    automatic: bool | None = None


class Intention(Mutation):
    revision: int = Field(ge=0)
    action: Literal["pause", "resume", "cancel", "reprioritize"]
    priority: int | None = Field(default=None, ge=0, le=10)


class Forget(Mutation):
    preview: bool = True


class Correction(Forget):
    text: Text


class Identity(Payload):
    core: Text
    provenance: Text
    rules: dict[str, str]
    preferences: dict[str, str]


class Profile(Mutation):
    profile: Identity


class Personality(Mutation):
    action: Literal[
        "create",
        "duplicate",
        "activate",
        "edit",
        "snapshot",
        "restore",
        "baseline",
        "recover",
        "import",
    ]
    id: Identifier | None = None
    revision: int | None = Field(default=None, ge=0)
    version: int | None = Field(default=None, ge=0)
    name: str | None = Field(default=None, min_length=1, max_length=64)
    preset: str | None = None
    mode: Literal["auto", "manual", "off"] | None = None
    core: str | None = Field(default=None, min_length=1, max_length=2000)
    trait: str | None = None
    config: dict[str, Any] | None = None
    value: dict[str, Any] | None = None
    document: dict[str, Any] | None = None


class Page(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offset: int = Field(default=0, ge=0, le=2**31 - 1)
    limit: int = Field(default=50, ge=1, le=100)


class TurnPage(Page):
    session: Identifier = "main"


def _error(request: Request, status: int, code: str) -> JSONResponse:
    return JSONResponse(
        {
            "request_id": request.state.request_id,
            "code": code,
            "retryable": status in (409, 429, 503),
        },
        status_code=status,
    )


def _same_origin(request: Request) -> bool:
    headers = request.headers
    hosts = headers.getlist("host")
    if len(hosts) != 1:
        return False
    host = hosts[0].lower()
    match = Origin.fullmatch(host)
    if not match:
        return False
    server = request.scope.get("server")
    if server and server[1] and int(match[1] or 80) != server[1]:
        return False
    origins = headers.getlist("origin")
    if request.method not in {"GET", "HEAD"} and not origins:
        return False
    if origins and origins != [f"http://{host}"]:
        return False
    return headers.get("sec-fetch-site", "none") in {"same-origin", "none"}


def _equal(left: str, right: str) -> bool:
    return secrets.compare_digest(left.encode(), right.encode())


async def _stream(
    runtime: RuntimePort, cursor: int, once: bool, closing: asyncio.Event
) -> AsyncIterator[str]:
    """Only JSON in data lines. Never interpolate event types as SSE fields."""
    heartbeat = time.monotonic()
    # Limit drain time when Uvicorn receives a normal shutdown signal.
    deadline = heartbeat + 20
    while not closing.is_set() and time.monotonic() < deadline:
        try:
            batch = await runtime.request("GET", "/events", {"cursor": cursor})
        except Exception:  # noqa: BLE001 - suppress internal errors at transport boundary
            yield "event: unavailable\ndata: {}\n\n"
            return
        gap = bool(batch.get("gap"))
        for event in batch["items"]:
            seq = int(event["id"])
            if seq <= cursor:
                continue
            if gap or seq != cursor + 1:
                yield "event: snapshot\ndata: {}\n\n"
                gap = False
            yield f"id: {seq}\nevent: update\ndata: {json.dumps(event)}\n\n"
            cursor = seq
        if gap:
            yield "event: snapshot\ndata: {}\n\n"
        if once:
            return
        if time.monotonic() - heartbeat > 10:
            yield ": alive\n\n"
            heartbeat = time.monotonic()
        await asyncio.sleep(0.15)


def source_stamp():
    root = Path(__file__).parent
    return tuple(
        (p.name, p.stat().st_mtime_ns, p.stat().st_size)
        for p in sorted(root.iterdir())
        if p.suffix in {".py", ".sql"} and p.name != "cli.py"
    )


def create_app(
    runtime: RuntimePort, pairing_code: str, desktop_code: str | None = None
) -> FastAPI:
    """Bind on loopback in a single worker. Credentials die with this instance."""
    if not pairing_code.strip():
        raise ValueError("A one-time pairing code is required")
    desktop_secret = (
        desktop_code.strip() if desktop_code and desktop_code.strip() else None
    )
    tickets: dict[str, float] = {}
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    closing = asyncio.Event()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await runtime.start()
        try:
            yield
        finally:
            await runtime.close()

    app = FastAPI(
        title="NYX",
        version="1.0",
        lifespan=lifespan,
        openapi_url=None,
        redirect_slashes=False,
    )

    def _is_public_static(path: str) -> bool:
        return path in (
            "/",
            "/classic",
            "/app.js",
            "/app.css",
            "/hud",
            "/hud/",
            "/brain",
            "/brain/",
            "/healthz",
        ) or path.startswith(("/hud/", "/brain/"))

    def guard(request: Request) -> JSONResponse | None:
        if not _same_origin(request):
            return _error(request, 403, "invalid_origin")
        path = request.url.path
        if closing.is_set():
            return _error(request, 503, "restarting")
        mutation = request.method not in {"GET", "HEAD"}
        desktop_auth_route = desktop_secret is not None and path in (
            "/v1/desktop/handoff",
            "/v1/desktop/redeem",
        )
        if (
            not _is_public_static(path)
            and path != "/v1/pair"
            and not desktop_auth_route
        ):
            auth = request.headers.getlist("authorization")
            if pairing_code or len(auth) != 1 or not _equal(auth[0], f"Bearer {token}"):
                return _error(request, 401, "pair_required")
            if mutation and not _equal(request.headers.get("x-nyx-csrf", ""), csrf):
                return _error(request, 403, "invalid_csrf")
        if mutation:
            length = request.headers.get("content-length", "")
            media = request.headers.get("content-type", "").partition(";")[0]
            if (
                "transfer-encoding" in request.headers
                or not re.fullmatch("[0-9]{1,6}", length)
                or int(length) > 131072
                or media.lower() != "application/json"
                or request.url.query
            ):
                return _error(request, 422, "json_body_required")
        return None

    @app.middleware("http")
    async def protect(request: Request, call_next: Any) -> Any:
        request.state.request_id = str(uuid4())
        try:
            result = guard(request) or await call_next(request)
        except Exception:  # noqa: BLE001 - never echo private runtime data to the HUD
            result = _error(request, 503, "runtime_unavailable")
        path = request.url.path
        is_brain = path == "/brain" or path.startswith("/brain/")
        is_hud_v2 = path in ("/", "/hud") or path.startswith("/hud/")
        csp = BRAIN_CSP if is_brain else (HUD_CSP if is_hud_v2 else CLASSIC_CSP)
        frame_opt = "SAMEORIGIN" if is_brain else "DENY"
        result.headers.update(
            {
                "Cache-Control": "no-store",
                "Content-Security-Policy": csp,
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": frame_opt,
                "Referrer-Policy": "no-referrer",
                "Cross-Origin-Resource-Policy": "same-origin",
                "X-Request-ID": request.state.request_id,
            }
        )
        return result

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, _: RequestValidationError) -> JSONResponse:
        return _error(request, 422, "invalid_input")

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return _error(request, exc.status_code, "invalid_route")

    async def call(request: Request, payload: Payload | Page | None = None) -> Any:
        data = payload.model_dump(exclude_none=True) if payload else {}
        if isinstance(payload, Mutation):
            request.state.request_id = payload.request_id
        try:
            result = await runtime.request(
                request.method, request.url.path.removeprefix("/v1"), data
            )
            if request.url.path == "/v1/restart" or (
                isinstance(payload, Control) and payload.action == "stop"
            ):
                closing.set()
            return result
        except PermissionError:
            return _error(request, 403, "scope_denied")
        except LookupError:
            return _error(request, 404, "not_found")
        except RuntimeError:
            return _error(request, 409, "state_conflict")
        except ValueError:
            return _error(request, 422, "invalid_input")
        except (ConnectionError, TimeoutError, OSError):
            return _error(request, 503, "runtime_unavailable")

    def page_with_manager(folder: Path) -> HTMLResponse:
        html = (folder / "index.html").read_text("utf8")
        return HTMLResponse(
            html.replace(
                "<!-- NYX_MATRIX -->", (HUD_V2 / "matrix.html").read_text("utf8")
            )
        )

    @app.get("/classic")
    async def home() -> HTMLResponse:
        return page_with_manager(HUD)

    @app.get("/app.js")
    async def javascript() -> FileResponse:
        return FileResponse(HUD / "app.js", media_type="text/javascript")

    @app.get("/app.css")
    async def css() -> FileResponse:
        return FileResponse(HUD / "app.css", media_type="text/css")

    def _serve_safe(
        base: Path, rel: str, *, blocked_top: set[str] | None = None
    ) -> FileResponse:
        if not base.is_dir():
            raise HTTPException(status_code=404)
        parts = Path(rel).parts
        if not parts or any(p in ("", ".", "..") or p.startswith(".") for p in parts):
            raise HTTPException(status_code=404)
        if blocked_top and parts[0].lower() in blocked_top:
            raise HTTPException(status_code=404)
        root = base.resolve()
        target = (root / rel).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            raise HTTPException(status_code=404)
        media = STATIC_TYPES.get(target.suffix.lower())
        if not media:
            raise HTTPException(status_code=404)
        return FileResponse(target, media_type=media)

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        return {
            "service": "nyx",
            "version": "1.0",
            "desktop": desktop_secret is not None,
        }

    @app.get("/")
    @app.get("/hud")
    @app.get("/hud/")
    @app.get("/hud/index.html")
    async def hud_v2_home() -> HTMLResponse:
        return page_with_manager(HUD_V2)

    @app.get("/hud/{asset:path}")
    async def hud_v2_asset(asset: str) -> FileResponse:
        return _serve_safe(HUD_V2, asset)

    @app.get("/brain")
    @app.get("/brain/")
    async def brain_home() -> FileResponse:
        return _serve_safe(
            BRAIN_DIR, "index.html", blocked_top={"screenshots", "readme.md"}
        )

    @app.get("/brain/{asset:path}")
    async def brain_asset(asset: str) -> FileResponse:
        return _serve_safe(BRAIN_DIR, asset, blocked_top={"screenshots", "readme.md"})

    @app.post("/v1/desktop/handoff")
    async def desktop_handoff(request: Request, data: Pair) -> Any:
        if not desktop_secret:
            return _error(request, 404, "invalid_route")
        if not _equal(desktop_secret, data.code):
            return _error(request, 403, "pair_refused")
        now = time.monotonic()
        expired = [k for k, exp in tickets.items() if exp <= now]
        for k in expired:
            tickets.pop(k, None)
        while len(tickets) >= 8:
            tickets.pop(next(iter(tickets)))
        ticket = secrets.token_urlsafe(24)
        tickets[ticket] = now + 30.0
        return {"ticket": ticket}

    @app.post("/v1/desktop/redeem")
    async def desktop_redeem(request: Request, data: Ticket) -> Any:
        nonlocal pairing_code
        if not desktop_secret:
            return _error(request, 404, "invalid_route")
        # Pop without await so concurrent requests cannot reuse the same ticket.
        exp = tickets.pop(data.ticket, None)
        if exp is None or exp <= time.monotonic():
            return _error(request, 403, "pair_refused")
        pairing_code = ""
        return {"token": token, "csrf": csrf}

    @app.post("/v1/pair")
    async def pair(request: Request, data: Pair) -> Any:
        nonlocal pairing_code
        if not pairing_code or not _equal(pairing_code, data.code):
            return _error(request, 403, "pair_refused")
        # Compare and consume without an await to prevent concurrent exchanges.
        pairing_code = ""
        return {"token": token, "csrf": csrf}

    loaded = source_stamp()
    app.state.backend_changed = lambda: source_stamp() != loaded

    @app.get("/v1/updates")
    async def updates() -> dict[str, bool]:
        return {"backend": app.state.backend_changed()}

    @app.get("/v1/status")
    async def status(request: Request) -> Any:
        return await call(request)

    @app.get("/v1/events")
    async def events(
        request: Request,
        cursor: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
        once: bool = False,
    ) -> Any:
        previous = request.headers.get("last-event-id")
        if previous is not None:
            if not re.fullmatch("[0-9]{1,19}", previous) or int(previous) >= 2**63:
                return _error(request, 422, "invalid_cursor")
            cursor = int(previous)
        return StreamingResponse(
            _stream(runtime, cursor, once, closing), media_type="text/event-stream"
        )

    @app.get("/v1/turns")
    async def turns(request: Request, page: Annotated[TurnPage, Query()]) -> Any:
        return await call(request, page)

    @app.post("/v1/turns", status_code=202)
    async def converse(request: Request, data: Turn) -> Any:
        return await call(request, data)

    @app.get("/v1/sessions")
    async def sessions(request: Request) -> Any:
        return await call(request)

    @app.post("/v1/sessions/purge")
    async def purge(request: Request, data: Purge) -> Any:
        return await call(request, data)

    @app.post("/v1/restart", status_code=202)
    async def restart(request: Request, data: Mutation) -> Any:
        return await call(request, data)

    @app.post("/v1/controls", status_code=202)
    async def control(request: Request, data: Control) -> Any:
        return await call(request, data)

    @app.get("/v1/sources/{key}")
    async def source(request: Request, key: Identifier) -> Any:
        return await call(request)

    @app.patch("/v1/intentions/{key}")
    async def adjust(request: Request, key: Identifier, data: Intention) -> Any:
        if (data.action == "reprioritize") != (data.priority is not None):
            return _error(request, 422, "invalid_priority")
        return await call(request, data)

    @app.post("/v1/memories/{key}/forget")
    async def forget(request: Request, key: Identifier, data: Forget) -> Any:
        return await call(request, data)

    @app.post("/v1/memories/{key}/correct")
    async def correct(request: Request, key: Identifier, data: Correction) -> Any:
        return await call(request, data)

    @app.get("/v1/personalities")
    async def personalities(request: Request) -> Any:
        return await call(request)

    @app.post("/v1/turbo")
    async def turbo(request: Request, data: Turbo) -> Any:
        return await call(request, data)

    @app.post("/v1/analyze", status_code=202)
    async def analyze(request: Request, data: Analyze) -> Any:
        return await call(request, data)

    @app.get("/v1/analysis/{key}")
    async def analysis_progress(request: Request, key: Identifier) -> Any:
        return await call(request)

    @app.get("/v1/personalities/{key}")
    async def personality_by_id(request: Request, key: Identifier) -> Any:
        return await call(request)

    @app.post("/v1/personalities")
    async def manage_personality(request: Request, data: Personality) -> Any:
        return await call(request, data)

    @app.post("/v1/profiles")
    async def save(request: Request, data: Profile) -> Any:
        return await call(request, data)

    @app.post("/v1/profiles/{key}/activate")
    @app.post("/v1/deliveries/{key}/ack")
    async def confirm(request: Request, key: Identifier, data: Mutation) -> Any:
        return await call(request, data)

    @app.get("/v1/runs")
    @app.get("/v1/reviews")
    @app.get("/v1/checkpoints")
    @app.get("/v1/actions")
    @app.get("/v1/intentions")
    @app.get("/v1/findings")
    @app.get("/v1/memories")
    @app.get("/v1/profiles")
    @app.get("/v1/deliveries")
    async def listing(request: Request, page: Annotated[Page, Query()]) -> Any:
        return await call(request, page)

    return app
