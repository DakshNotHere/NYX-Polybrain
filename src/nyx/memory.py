"""Versioned, source-backed local memory and lexical recall."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from .execution import (
    Artifacts,
    Grant,
    ScopeError,
    candidates,
    digest,
    read_text,
    safe_text,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS mem_files (
    id TEXT PRIMARY KEY, grant_id TEXT NOT NULL, relative TEXT NOT NULL,
    version TEXT NOT NULL, revision INTEGER NOT NULL, present INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS mem_records (
    id TEXT PRIMARY KEY, source TEXT REFERENCES mem_files(id),
    version TEXT NOT NULL, revision INTEGER NOT NULL,
    origin TEXT NOT NULL, start INTEGER NOT NULL, end INTEGER NOT NULL,
    kind TEXT NOT NULL, confidence TEXT NOT NULL,
    text TEXT NOT NULL, created REAL NOT NULL,
    supersedes TEXT REFERENCES mem_records(id),
    state TEXT NOT NULL CHECK (state IN ('current','stale','forgotten'))
);
CREATE INDEX IF NOT EXISTS mem_by_source ON mem_records(source,state);
CREATE INDEX IF NOT EXISTS mem_by_version ON mem_records(version);
CREATE INDEX IF NOT EXISTS mem_recent ON mem_records(state,created);
CREATE INDEX IF NOT EXISTS mem_by_revision ON mem_records(supersedes);
CREATE TABLE IF NOT EXISTS mem_links (
    child TEXT NOT NULL REFERENCES mem_records(id),
    parent TEXT NOT NULL REFERENCES mem_records(id),
    relation TEXT NOT NULL CHECK (relation IN ('derived','associated')),
    PRIMARY KEY(child, parent, relation)
);
CREATE INDEX IF NOT EXISTS mem_by_parent ON mem_links(parent);
CREATE TABLE IF NOT EXISTS mem_suppressed (token TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS mem_overrides (
    source TEXT NOT NULL, version TEXT NOT NULL, PRIMARY KEY(source,version)
);
CREATE TABLE IF NOT EXISTS mem_artifacts (
    operation TEXT PRIMARY KEY, grant_id TEXT NOT NULL,
    sha256 TEXT NOT NULL, stage TEXT NOT NULL, state TEXT NOT NULL, created REAL NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS mem_search USING fts5(text, origin, tokenize='porter unicode61');
CREATE TRIGGER IF NOT EXISTS mem_insert AFTER INSERT ON mem_records
WHEN new.state='current' BEGIN
    INSERT INTO mem_search(rowid,text,origin) VALUES (new.rowid,new.text,new.origin);
END;
CREATE TRIGGER IF NOT EXISTS mem_retire AFTER UPDATE OF state ON mem_records
WHEN old.state='current' AND new.state<>'current' BEGIN
    DELETE FROM mem_search WHERE rowid=old.rowid;
END;
"""

_NOISE = """
a an and are as at be by can could do does for from had has have how i if in is it its me my
of on or our so that the their them then there this to us was we were what when where which
who why will with would you your tell please about earlier remember
"""
STOP = frozenset(_NOISE.split())


def install(db: sqlite3.Connection) -> None:
    """Install idempotently without executescript's implicit commit."""
    with _atomic(db):
        statement = ""
        for line in SCHEMA.splitlines():
            statement += line + "\n"
            if sqlite3.complete_statement(statement):
                db.execute(statement)
                statement = ""
        if sqlite3.sqlite_version_info >= (3, 42):
            db.execute(
                "INSERT INTO mem_search(mem_search,rank) VALUES('secure-delete',1)"
            )


@contextmanager
def _atomic(db: sqlite3.Connection) -> Iterator[None]:
    db.execute("SAVEPOINT memory_write")
    try:
        yield
        db.execute("RELEASE memory_write")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK TO memory_write")
            db.execute("RELEASE memory_write")
        raise


def _chunks(text: str, size: int = 1200) -> Iterator[tuple[int, int]]:
    start = 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            for boundary in ("\n#", "\n\n", "\n", " "):
                cut = text.rfind(boundary, start + size // 3, end)
                if cut >= 0:
                    end = cut + 1
                    break
        if text[start:end].strip():
            yield start, end
        start = end


def _tokens(query: str) -> str:
    words = re.findall(r"[^\W_]+", query[:4096].casefold())
    selected = dict.fromkeys(w for w in words if w not in STOP and len(w) <= 100)
    return " OR ".join(f'"{w}"' for w in list(selected)[:32])


def _valid_text(text: str) -> None:
    if not isinstance(text, str) or not text.strip() or len(text) > 262144:
        raise ValueError("Expected nonempty, bounded text")
    if not safe_text(text):
        raise ScopeError()


def _source(grant: Grant, relative: str) -> str:
    return digest(os.path.normcase(grant.path / relative).encode())


class Memory:
    """Use on the store's serialized writer. A grant set is immutable per instance."""

    def __init__(self, db: sqlite3.Connection, roots: list[Path], output: Path):
        self.db = db
        self.grants: dict[str, Grant] = {}
        self.missing = 0
        for root in roots:
            try:
                grant = Grant.bind(Path(root))
            except FileNotFoundError:
                self.missing += 1
                continue
            if any(
                grant.path.is_relative_to(g.path) or g.path.is_relative_to(grant.path)
                for g in self.grants.values()
            ):
                raise ScopeError()
            self.grants[grant.id] = grant
        db_path = db.execute("PRAGMA database_list").fetchone()[2]
        for grant in self.grants.values():
            if (
                output.is_relative_to(grant.path)
                or grant.path.is_relative_to(output)
                or db_path
                and Path(db_path).resolve().is_relative_to(grant.path)
            ):
                raise ScopeError()
        destination = Grant.bind(Path(output), create=True)
        if any(
            destination.path.is_relative_to(g.path)
            or g.path.is_relative_to(destination.path)
            for g in self.grants.values()
        ):
            raise ScopeError()
        self._artifacts = Artifacts(db, destination)

    def publish(
        self, key: str, content: str, *, authorize: Callable[[], bool] = lambda: True
    ) -> dict:
        return self._artifacts.publish(key, content, authorize)

    def reconcile(self) -> dict[str, int]:
        return self._artifacts.reconcile()

    def _insert(
        self,
        text: str,
        kind: str,
        origin: str,
        *,
        source: str | None = None,
        version: str | None = None,
        start: int = 0,
        revision: int = 1,
        confidence: str = "unknown",
        supersedes: str | None = None,
    ) -> str:
        identifier = str(uuid.uuid4())
        self.db.execute(
            """INSERT INTO mem_records(id,source,version,revision,origin,start,end,kind,
                   confidence,text,created,supersedes,state)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'current')""",
            (
                identifier,
                source,
                version or digest(text.encode()),
                revision,
                origin or f"local/{identifier}",
                start,
                start + len(text),
                kind,
                confidence,
                text,
                time.time(),
                supersedes,
            ),
        )
        return identifier

    def _retire(self, ids: Sequence[str]) -> None:
        self.db.execute(
            """WITH RECURSIVE retired(id) AS (
                SELECT value FROM json_each(?)
                UNION SELECT child FROM mem_links JOIN retired ON parent=retired.id WHERE relation='derived'
               )
               UPDATE mem_records SET state='stale'
               WHERE state='current' AND id IN retired""",
            (json.dumps(list(ids)),),
        )

    def _retire_file(self, source: str) -> None:
        ids = self.db.execute(
            "SELECT id FROM mem_records WHERE source=? AND state='current'", (source,)
        )
        self._retire([r[0] for r in ids])
        self.db.execute("UPDATE mem_files SET present=0 WHERE id=?", (source,))

    def index(self) -> dict[str, int]:
        """Rebuild changed evidence per file. No disk reads inside write transactions."""
        stats = {
            "indexed": 0,
            "unchanged": 0,
            "retired": 0,
            "skipped": 0,
            "missing_roots": self.missing,
        }
        seen: set[str] = set()
        for grant in self.grants.values():
            for relative in candidates(grant):
                source = _source(grant, relative)
                try:
                    text, version = read_text(grant, relative)
                except ScopeError:
                    stats["skipped"] += 1
                    continue
                if self.db.execute(
                    """SELECT 1 FROM mem_suppressed WHERE token IN (?1,?2)
                       AND NOT EXISTS (SELECT 1 FROM mem_overrides WHERE source=?1 AND version=?2)""",
                    (source, version),
                ).fetchone():
                    stats["skipped"] += 1
                    continue
                seen.add(source)
                prior = self.db.execute(
                    "SELECT version,revision,present,grant_id FROM mem_files WHERE id=?",
                    (source,),
                ).fetchone()
                if prior and prior[2] and prior[0] == version and prior[3] == grant.id:
                    stats["unchanged"] += 1
                    continue
                revision = prior[1] + 1 if prior else 1
                with _atomic(self.db):
                    if prior:
                        self._retire_file(source)
                    self.db.execute(
                        """INSERT INTO mem_files VALUES(?,?,?,?,?,1)
                           ON CONFLICT(id) DO UPDATE SET grant_id=excluded.grant_id,
                           relative=excluded.relative, version=excluded.version,
                           revision=excluded.revision,present=1""",
                        (source, grant.id, relative, version, revision),
                    )
                    for start, end in _chunks(text):
                        self._insert(
                            text[start:end],
                            "file",
                            f"project/{grant.id[:10]}/{relative}",
                            source=source,
                            version=version,
                            start=start,
                            revision=revision,
                            confidence="observed",
                        )
                stats["indexed"] += 1
        for (source,) in self.db.execute(
            "SELECT id FROM mem_files WHERE present=1"
        ).fetchall():
            if source not in seen:
                with _atomic(self.db):
                    self._retire_file(source)
                stats["retired"] += 1
        return stats

    def add(
        self,
        text: str,
        kind: str = "statement",
        origin: str = "",
        *,
        refs: Sequence[str] = (),
        confidence: str = "unknown",
    ) -> str:
        _valid_text(text)
        if kind == "file" or not re.fullmatch(r"[\w. -]{1,64}", kind):
            raise ValueError("Invalid memory kind")
        if kind in {"hypothesis", "summary", "finding", "verified"} and not refs:
            raise ValueError("Derived memory needs sources")
        if not safe_text(origin):
            raise ScopeError()
        parents = [self.read(i) for i in dict.fromkeys(refs)]
        if kind == "verified" and not any(
            p["kind"] in ("file", "observation") for p in parents
        ):
            raise ValueError("Direct support required")
        with _atomic(self.db):
            key = self._insert(text, kind, origin, confidence=confidence)
            self.db.executemany(
                "INSERT INTO mem_links VALUES(?,?,'derived')",
                ((key, p["id"]) for p in parents),
            )
        return key

    def associate(self, left: str, right: str) -> None:
        if left == right or not self.valid(left) or not self.valid(right):
            raise ScopeError()
        self.db.execute(
            "INSERT OR IGNORE INTO mem_links VALUES(?,?,'associated')",
            sorted((left, right)),
        )

    def _read(self, key: str, cache: dict[str, tuple[str, str]]) -> dict:
        row = self.db.execute(
            "SELECT * FROM mem_records WHERE id=? AND state='current'", (key,)
        ).fetchone()
        if not row:
            raise ScopeError()
        ancestors = self.db.execute(
            """WITH RECURSIVE dependencies(id) AS (
                SELECT ? UNION SELECT parent FROM mem_links JOIN dependencies
                ON child=dependencies.id WHERE relation='derived'
               )
               SELECT r.state,r.source,r.version,r.start,r.end,r.text,r.kind,
                      f.present,f.grant_id,f.relative,f.version AS file_version
               FROM mem_records r JOIN dependencies d ON d.id=r.id
               LEFT JOIN mem_files f ON f.id=r.source""",
            (key,),
        )
        for item in ancestors:
            if item["state"] != "current":
                raise ScopeError()
            source = item["source"]
            if source is None:
                continue
            grant = self.grants.get(item["grant_id"])
            if not grant or not item["present"]:
                raise ScopeError()
            if source not in cache:
                # Bound transient source text even on a wide query.
                if len(cache) >= 8:
                    del cache[next(iter(cache))]
                cache[source] = read_text(grant, item["relative"])
            text, version = cache[source]
            if version != item["file_version"] or (
                item["kind"] == "file"
                and (
                    version != item["version"]
                    or text[item["start"] : item["end"]] != item["text"]
                )
            ):
                raise ScopeError()
        result = dict(row)
        result["refs"] = [
            r[0]
            for r in self.db.execute(
                "SELECT parent FROM mem_links WHERE child=? AND relation='derived'",
                (key,),
            )
        ]
        return result

    def read(self, id: str) -> dict:
        return self._read(id, {})

    def valid(self, id: str) -> bool:
        try:
            self.read(id)
            return True
        except ScopeError:
            return False

    def recall(self, query: str, limit: int = 5, *, scope: str = "all") -> list[dict]:
        if not 1 <= limit <= 100 or scope not in ("all", "memory", "project"):
            raise ValueError("Invalid search scope or limit")
        match = _tokens(query)
        if not match:
            return []
        candidates = self.db.execute(
            """SELECT r.id, -bm25(mem_search,1.0,0.3) AS score
               FROM mem_search JOIN mem_records r ON r.rowid=mem_search.rowid
               WHERE mem_search MATCH ? AND r.state='current'
               AND (?='all' OR ((source IS NOT NULL)=(?='project')))
               ORDER BY score DESC, created DESC, r.rowid DESC LIMIT ?""",
            (match, scope, scope, limit * 8),
        ).fetchall()
        scores = {r[0]: r[1] for r in candidates}
        for key, score in candidates[:limit]:
            for (related,) in self.db.execute(
                """SELECT parent FROM mem_links WHERE child=?
                   UNION SELECT child FROM mem_links WHERE parent=? LIMIT 12""",
                (key, key),
            ):
                scores[related] = max(scores.get(related, 0), score * 0.30)
        cache: dict[str, tuple[str, str]] = {}
        now = time.time()
        hits = []
        for key, score in scores.items():
            try:
                item = self._read(key, cache)
            except ScopeError:
                continue
            if scope != "all" and (scope == "project") != (item["source"] is not None):
                continue
            weight = {
                "file": 1.3,
                "observation": 1.3,
                "correction": 1.4,
                "verified": 1.15,
                "summary": 0.7,
                "hypothesis": 0.45,
            }.get(item["kind"], 1)
            age_days = max(0, now - item["created"]) / 86400
            item["score"] = score * weight * (1 + 0.1 / (age_days + 1))
            hits.append(item)
        hits.sort(key=lambda r: (-r["score"], -r["created"], r["id"]))
        seen: set[str] = set()
        distinct: list[dict] = []
        more: list[dict] = []
        for item in hits:
            group = item["source"] or item["origin"]
            (more if group in seen else distinct).append(item)
            seen.add(group)
        return (distinct + more)[:limit]

    def affected(self, id: str, *, forget: bool = True) -> list[str]:
        """Preview impact. Forget includes the source family and all prior revisions."""
        row = self.db.execute(
            "SELECT source FROM mem_records WHERE id=? AND state<>'forgotten'", (id,)
        ).fetchone()
        if row is None:
            raise ScopeError()
        return [
            r[0]
            for r in self.db.execute(
                """WITH RECURSIVE impacted(type,id) AS (
                SELECT 'record',?1
                UNION SELECT 'record',child FROM mem_links JOIN impacted i ON parent=i.id
                WHERE relation='derived' AND i.type='record'
                UNION SELECT 'record',r.supersedes FROM mem_records r JOIN impacted i ON i.id=r.id
                WHERE ?2 AND i.type='record' AND r.supersedes IS NOT NULL
                UNION SELECT 'record',r.id FROM mem_records r JOIN impacted i ON i.id=r.supersedes
                WHERE ?2 AND i.type='record'
                UNION SELECT 'source',r.source FROM mem_records r JOIN impacted i ON i.id=r.id
                WHERE ?2 AND i.type='record' AND r.source IS NOT NULL
                UNION SELECT 'version',r.version FROM mem_records r JOIN impacted i ON i.id=r.id
                WHERE ?2 AND i.type='record' AND r.kind='file'
                UNION SELECT 'record',r.id FROM mem_records r JOIN impacted i ON i.id=r.source
                WHERE i.type='source'
                UNION SELECT 'record',r.id FROM mem_records r JOIN impacted i ON i.id=r.version
                WHERE i.type='version' AND r.kind='file'
               ) SELECT i.id FROM impacted i JOIN mem_records r ON i.id=r.id
                 WHERE i.type='record' AND r.state<>'forgotten'""",
                (id, forget),
            )
        ]

    def correct(self, id: str, text: str) -> str:
        _valid_text(text)
        old = self.read(id)
        with _atomic(self.db):
            self._retire([id])
            key = self._insert(
                text,
                "correction",
                old["origin"],
                source=old["source"],
                revision=old["revision"] + 1,
                confidence="user-corrected",
                supersedes=id,
            )
            self.db.executemany(
                "INSERT INTO mem_links VALUES(?,?,'derived')",
                ((key, parent) for parent in old["refs"]),
            )
            return key

    def forget(self, id: str) -> list[str]:
        with _atomic(self.db):
            affected = self.affected(id)
            ids = json.dumps(affected)
            self.db.execute(
                """DELETE FROM mem_overrides WHERE source IN (
                   SELECT source FROM mem_records WHERE id IN (SELECT value FROM json_each(?)))""",
                (ids,),
            )
            for column in ("source", "version"):
                self.db.execute(
                    f"""INSERT OR IGNORE INTO mem_suppressed
                        SELECT {column} FROM mem_records WHERE source IS NOT NULL
                        AND id IN (SELECT value FROM json_each(?))""",
                    (ids,),
                )
            self.db.execute(
                """UPDATE mem_records SET state='forgotten', text='', origin='', confidence='unknown'
                   WHERE id IN (SELECT value FROM json_each(?))""",
                (ids,),
            )
            self.db.execute(
                """UPDATE mem_files SET present=0,relative='' WHERE id IN (
                   SELECT source FROM mem_records WHERE id IN (SELECT value FROM json_each(?)))""",
                (ids,),
            )
            self.db.execute(
                """DELETE FROM mem_links WHERE child IN (SELECT value FROM json_each(?))
                   OR parent IN (SELECT value FROM json_each(?))""",
                (ids, ids),
            )
        return affected

    def reauthorize(self, grant_id: str, relative: str) -> None:
        """Owner-only explicit reimport. Existing forgotten records stay redacted."""
        grant = self.grants.get(grant_id)
        if not grant:
            raise ScopeError()
        _, version = read_text(grant, relative)
        source = _source(grant, relative)
        with _atomic(self.db):
            self.db.execute("DELETE FROM mem_suppressed WHERE token=?", (source,))
            self.db.execute(
                "INSERT OR IGNORE INTO mem_overrides VALUES(?,?)", (source, version)
            )

    def list(self, limit: int = 50, offset: int = 0) -> list[dict]:
        if not 1 <= limit <= 200 or offset < 0:
            raise ValueError("Invalid page")
        rows = self.db.execute(
            "SELECT id FROM mem_records WHERE state='current' ORDER BY created DESC,rowid DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
        cache: dict[str, tuple[str, str]] = {}
        items = []
        for (key,) in rows:
            try:
                items.append(self._read(key, cache))
            except ScopeError:
                continue
        return items
