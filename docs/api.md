# NYX developer HUD and local API

Start one server with `uv run nyx serve --profile demo`. Open the exact loopback address in the terminal and enter its pairing code. A new runtime instance needs a fresh pairing. Close the tab to disconnect without pausing the worker. Reopen the same address in the same browser profile to reconnect. To reset a lost pairing or move to another browser, restart the server. Use only a private, trusted local browser profile. Reuse of the same loopback port by another application is outside this trust boundary.

The top badge identifies live or simulated operation. Pause affects background work. Resume releases the hold. Stop requests a persistent stop and server exit. Restart and resume to enable work after a stop. Provider activity can continue while a cancellation drains. Inspect the runtime and run records to check actual state.

The session selector opens or creates a named conversation. Enter sends, Shift+Enter adds a line. Use the inspector to browse model assignments, intentions, findings, identity, model runs, tool calls, reviews, steps and pending results. Expand rows to inspect provenance, follow source references, acknowledge a result or change priority. Correct and forget preview affected IDs first. Existing exports and backups can outlive these edits. Profile edits create drafts until explicitly activated. The browser consumes the same public endpoints as a local API client.

## Transport

Serve over HTTP on loopback only. Use one worker, a high-entropy pairing code, no trusted forwarding headers and no reverse proxy. Only the page, JavaScript, stylesheet and pairing endpoint are public. Mutations require the exact `Origin` including scheme and port, a JSON body with Content-Length at most 131072 bytes and no query string. Foreign origins and cross-site fetches are denied on reads too. No CORS grants, remote scripts, cookies or HTML rendering of retrieved records.

1. POST `/v1/pair` with `{"code":"<terminal code>"}`. A single successful request consumes the code and returns `token` and `csrf` strings.
2. Send `Authorization: Bearer <token>` on every subsequent call and `X-Nyx-CSRF: <csrf>` on every write. The HUD keeps these in local storage for reconnect. They expire with the runtime process. Keep credentials out of URLs and logs.
3. Use a fresh opaque `request_id` on every mutation except pairing. Retry the same operation with the same ID. Include the current integer `revision` on controls and intention changes. On a conflict, reload the latest state before deciding whether to submit a new request.

All endpoints below use the `/v1` prefix. An identifier can contain 1 to 128 ASCII alphanumerics, hyphens, underscores, periods or colons. Lists return `{"items":[...]}` with optional query fields `offset` (default 0) and `limit` (1–100, default 50). Unknown mutation fields are rejected. Each response includes `X-Request-ID`. Errors return `{request_id,code,retryable}` with HTTP 401 for missing pairing, 403 for denied access, 404 for unavailable records, 409 for conflicts, 422 for invalid requests and 503 for unavailable services. Internal exceptions and rejected content are withheld.

|Method and route|Purpose and fields beyond request ID|
|---|---|
|GET /status|Runtime mode, revision, profile, model assignments, worker, resources, usage, configuration and errors|
|GET /turns|Latest page for query field `session` (default main), oldest first within page|
|POST /turns|Text up to 16000 characters and optional session. HTTP 202 acknowledges submission. Check turn state for completion.|
|GET /events|SSE with optional nonnegative cursor. Last-Event-ID overrides cursor. Set once=true for one batch.|
|GET /runs, /actions, /intentions, /findings, /reviews, /checkpoints, /deliveries, /memories, /profiles|Paginated inspection|
|GET /sources/{id}|Read current authorized evidence by opaque ID|
|POST /controls|Revision and action of pause, resume or stop. HTTP 202 acknowledges the request.|
|PATCH /intentions/{id}|Revision and action of pause, resume, cancel or reprioritize. Only reprioritize takes integer priority 0–10.|
|POST /deliveries/{id}/ack|Acknowledge receipt|
|POST /memories/{id}/forget or /correct|Default preview true. Add text for correction. Review affected records and submit separately with preview false to commit.|
|POST /profiles|Profile object with core, provenance, rules and preferences. The last two are string-to-string maps.|
|POST /profiles/{id}/activate|Activate a saved profile revision|

Events use `event: update` with a JSON payload containing id, type and data. A delta holds accumulated text for the turn. Treat snapshots as authoritative. Reload state on `event: snapshot`, reconnect on `event: unavailable` or stream closure, and resume after the last fully decoded event ID. The server samples the event store at 150 ms intervals, sends a heartbeat during idle periods and rotates the stream after 20 seconds. The HUD uses fetch to attach its authorization header.

Run `uv run pytest tests/test_api.py` for transport contracts. The test port is simulated. These tests cover routing, lifecycle, validation, error redaction, session isolation, concurrent one-time pairing, event cursors and static asset consistency. Duplicate delivery behavior and runtime effects require the SQLite integration suite.
