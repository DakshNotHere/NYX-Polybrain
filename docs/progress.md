# Implementation log

A0 — Source hash verified. Repository initialized. No historical components imported.
A0 — uv synced CPython 3.12 and locked dependencies. FTS5 present. Settings isolation test passed on Windows. CI configured, hosted results pending.
A1 — SQLite schema, lock, durable leases, restart, daily reservations, rollback and backup restore verified with uv run pytest tests/test_store.py (2 passed). End-to-end lifecycle verification follows integration.
B1 — Memory and execution landed independently of the HUD. Re-ran 83 tests on Windows covering synthetic recall, path containment, corrections, forgetting, receipts and process death. See memory.md.
A2/B2 — 119 offline provider, HUD and integrated runtime tests passed together on Windows. Demo init and doctor ran with FTS and role assignments. First simulated investigation and baseline resumed with one pending delivery. Live development smoke details in providers.md. Full trials follow.
