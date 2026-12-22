# Implementation log

A0 — Source hash verified. Repository initialized. No historical components imported.
A0 — uv synced CPython 3.12 and locked dependencies. FTS5 present. Settings isolation test passed on Windows. CI configured, hosted results pending.
A1 — SQLite schema, lock, durable leases, restart, daily reservations, rollback and backup restore verified with uv run pytest tests/test_store.py (2 passed). End-to-end lifecycle verification follows integration.
