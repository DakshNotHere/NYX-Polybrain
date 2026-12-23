"""Narrow, local evidence tools. No provider-controlled paths or execution."""

from __future__ import annotations

import ctypes
import hashlib
import os
import re
import sqlite3
import stat
import sys
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

if TYPE_CHECKING:
    from .memory import Memory

MAX_INPUT = 2 * 1024 * 1024
MAX_OUTPUT = 256 * 1024
TEXT_TYPES = {".txt", ".md", ".rst"}
PRIVATE_NAME = re.compile(
    r"secret|credential|password|passwd|token|private[-_ ]?key|api[-_ ]?key|"
    r"^id_(?:rsa|ed25519)|^auth[.-]|^env[.-]|^cookies?[.-]|^vault[.-]",
    re.IGNORECASE,
)
PRIVATE_TEXT = re.compile(
    r"-----BEGIN [\w ]*PRIVATE KEY-----|"
    r"""(?:password|passwd|api[_ -]?key|access[_ -]?key|secret|(?:auth[_ -]?)?token)["']?\s*[:=]\s*\S"""
    r"|authorization:\s*(?:basic|bearer)\s+\S|https?://[^/:\s]+:[^/\s]+@"
    r"|(?<!\w)(?:sk-|ghp_|github_pat_|AKIA)[\w-]{12,}",
    re.IGNORECASE,
)
INVALID = re.compile(
    r'[\x00-\x1f\\/:*?"<>|]|^(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]) *(?:\.|$)',
    re.IGNORECASE,
)


class ScopeError(PermissionError):
    """Intentional, redacted denial. Never give an agent an arbitrary path."""

    def __init__(self) -> None:
        super().__init__("Outside scope, invalid, missing or stale")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_text(text: str) -> bool:
    return "\x00" not in text and PRIVATE_TEXT.search(text) is None


def _name(name: str, *, project: bool = False) -> None:
    if (
        not name
        or name != name.strip()
        or name.endswith(".")
        or INVALID.search(name)
        or (project and re.search(r"~\d", name))
        or (project and (name.startswith(".") or PRIVATE_NAME.search(name)))
    ):
        raise ScopeError()


def _directory(path: Path, *, project: bool = False) -> os.stat_result:
    info = path.lstat()
    attributes = getattr(info, "st_file_attributes", 0)
    if (
        not stat.S_ISDIR(info.st_mode)
        or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or project
        and attributes & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM)
    ):
        raise ScopeError()
    return info


def _root(path: Path, *, create: bool = False) -> os.stat_result:
    # Validate lexical form before any lookup, especially UNC/device prefixes.
    if (
        not path.is_absolute()
        or path == path.parent
        or path.anchor.startswith(("\\\\", "//"))
    ):
        raise ScopeError()
    if sys.platform == "win32" and ctypes.windll.kernel32.GetDriveTypeW(
        str(path.anchor)
    ) not in (2, 3):
        raise ScopeError()
    current = Path(path.anchor)
    for name in path.parts[1:]:
        _name(name)
        current /= name
        try:
            info = _directory(current)
        except FileNotFoundError:
            if not create:
                raise
            current.mkdir(mode=0o700)
            info = _directory(current)
    return info


def _long_path(path: Path) -> Path:
    # TEMP on Windows often contains an 8.3 account directory. Expand only
    # owner-configured roots, after checking their full lexical ancestor chain.
    if sys.platform == "win32":
        buf = ctypes.create_unicode_buffer(32768)
        n = ctypes.windll.kernel32.GetLongPathNameW(str(path), buf, len(buf))
        if not 0 < n < len(buf):
            raise ScopeError()
        return Path(buf.value)
    return path


@dataclass(frozen=True)
class Grant:
    path: Path
    stamp: tuple[int, int]
    id: str

    @classmethod
    def bind(cls, path: Path, *, create: bool = False) -> Grant:
        info = _root(path, create=create)
        path = _long_path(path)
        if not os.path.samestat(_root(path), info):
            raise ScopeError()
        stamp = info.st_dev, info.st_ino
        return cls(path, stamp, digest(f"{os.path.normcase(path)}:{stamp}".encode()))

    def check(self) -> None:
        info = _root(self.path)
        if self.stamp != (info.st_dev, info.st_ino):
            raise ScopeError()


def _opened(fd: int) -> Path:
    if sys.platform == "win32":
        import msvcrt

        handle = ctypes.c_void_p(msvcrt.get_osfhandle(fd))
        buf = ctypes.create_unicode_buffer(32768)
        n = ctypes.windll.kernel32.GetFinalPathNameByHandleW(handle, buf, len(buf), 0)
        if not 0 < n < len(buf):
            raise ScopeError()
        return Path(buf.value.removeprefix("\\\\?\\"))
    # Fail closed on hosts without descriptor-backed paths.
    return Path(os.readlink(f"/proc/self/fd/{fd}"))


def _file(info: os.stat_result, limit: int) -> None:
    unsafe = (
        stat.FILE_ATTRIBUTE_REPARSE_POINT
        | stat.FILE_ATTRIBUTE_HIDDEN
        | stat.FILE_ATTRIBUTE_SYSTEM
    )
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or info.st_size > limit
        or getattr(info, "st_file_attributes", 0) & unsafe
    ):
        raise ScopeError()


def _verified_bytes(grant: Grant, path: Path, limit: int) -> bytes:
    grant.check()
    prior = path.lstat()
    _file(prior, limit)
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    with os.fdopen(os.open(path, flags), "rb") as handle:
        fd = handle.fileno()
        info = os.fstat(fd)
        _file(info, limit)
        if _opened(fd) != path or not os.path.samestat(info, prior):
            raise ScopeError()
        grant.check()
        raw = handle.read(limit + 1)
        after = path.lstat()
        _file(after, limit)
        if (
            len(raw) > limit
            or len(raw) != info.st_size
            or after.st_mtime_ns != info.st_mtime_ns
            or not os.path.samestat(after, info)
        ):
            raise ScopeError()
    return raw


def read_text(grant: Grant, relative: str) -> tuple[str, str]:
    try:
        grant.check()
        parts = relative.split("/")
        path = grant.path
        for i, name in enumerate(parts):
            _name(name, project=True)
            path /= name
            if i < len(parts) - 1:
                _directory(path, project=True)
        if path.suffix.lower() not in TEXT_TYPES:
            raise ScopeError()
        raw = _verified_bytes(grant, path, MAX_INPUT)
        text = raw.decode("utf-8")
        if not safe_text(text):
            raise ScopeError()
        return text, digest(raw)
    except (OSError, UnicodeError):
        raise ScopeError() from None


def candidates(grant: Grant) -> Iterator[str]:
    stack = [grant.path]
    while stack:
        directory = stack.pop()
        try:
            grant.check()
            _directory(directory, project=True)
            for entry in sorted(directory.iterdir()):
                try:
                    _name(entry.name, project=True)
                    info = entry.lstat()
                    if stat.S_ISDIR(info.st_mode):
                        _directory(entry, project=True)
                        stack.append(entry)
                    elif (
                        stat.S_ISREG(info.st_mode)
                        and entry.suffix.lower() in TEXT_TYPES
                    ):
                        yield entry.relative_to(grant.path).as_posix()
                except OSError:
                    continue
        except OSError:
            continue


def _publish_new(stage: Path, target: Path) -> None:
    # NT rename is no-clobber. POSIX rename overwrites, so link instead.
    if sys.platform == "win32":
        stage.rename(target)
    else:
        os.link(stage, target)
        stage.unlink()
        fd = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


class Artifacts:
    """Journal before side effects. Call serially from the single writer."""

    def __init__(self, db: sqlite3.Connection, grant: Grant):
        self.db = db
        self.grant = grant

    def _verify(self, operation: str, expected: str, name: str) -> dict:
        path = self.grant.path / name
        data = _verified_bytes(self.grant, path, MAX_OUTPUT)
        if digest(data) != expected:
            raise ScopeError()
        self.db.execute(
            "UPDATE mem_artifacts SET state='verified' WHERE operation=?", (operation,)
        )
        return {"name": name, "sha256": expected, "size": len(data), "verified": True}

    def _recover(
        self, operation: str, expected: str, name: str, stage: Path
    ) -> dict | None:
        self.grant.check()
        target = self.grant.path / name
        if os.path.lexists(target):
            if os.path.lexists(stage) and os.path.samestat(
                target.lstat(), stage.lstat()
            ):
                # POSIX crash between exclusive link and removing our private stage.
                stage.unlink()
            return self._verify(operation, expected, name)
        if os.path.lexists(stage):
            # A process died after preparing bytes but before committing an
            # externally visible effect. Only remove our verified private stage.
            if digest(_verified_bytes(self.grant, stage, MAX_OUTPUT)) != expected:
                raise ScopeError()
            stage.unlink()
        return None

    def reconcile(self) -> dict[str, int]:
        counts = {"recovered": 0, "pending": 0, "blocked": 0}
        for operation, expected, token in self.db.execute(
            "SELECT operation,sha256,stage FROM mem_artifacts WHERE grant_id=? AND state='planned'",
            (self.grant.id,),
        ).fetchall():
            try:
                result = self._recover(
                    operation, expected, self._name(operation), self._stage(token)
                )
                counts["recovered" if result else "pending"] += 1
            except OSError:
                counts["blocked"] += 1
        return counts

    def _stage(self, token: str) -> Path:
        return self.grant.path / f".{uuid.UUID(token).hex}.tmp"

    @staticmethod
    def _name(op: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{64}", op):
            raise ScopeError()
        return f"research-{op}.md"

    def publish(self, key: str, content: str, authorize: Callable[[], bool]) -> dict:
        if not key.strip() or len(key) > 256 or not content.strip():
            raise ValueError("Missing or invalid artifact key/content")
        encoded = content.encode("utf-8")
        if len(encoded) > MAX_OUTPUT or not safe_text(content) or not authorize():
            raise ScopeError()
        self.grant.check()
        op, expected = digest(key.encode()), digest(encoded)
        name = self._name(op)
        target = self.grant.path / name
        row = self.db.execute(
            "SELECT grant_id,sha256,state,stage FROM mem_artifacts WHERE operation=?",
            (op,),
        ).fetchone()
        if row:
            grant_id, prior, state, token = row
            if grant_id != self.grant.id or prior != expected:
                raise ScopeError()
            receipt = self._recover(op, expected, name, self._stage(token))
            if receipt:
                return receipt
            if state == "verified":
                raise ScopeError()  # Never recreate a removed, previously verified export.
        elif os.path.lexists(target):
            raise ScopeError()
        if self.db.in_transaction:
            raise RuntimeError(
                "Publish outside work transactions to persist the operation journal"
            )
        token = uuid.uuid4().hex
        stage = self._stage(token)
        self.db.execute(
            """INSERT INTO mem_artifacts(operation,grant_id,sha256,stage,state,created)
               VALUES (?,?,?,?,'planned',?) ON CONFLICT(operation) DO UPDATE SET stage=excluded.stage""",
            (op, self.grant.id, expected, token, time.time()),
        )
        self.grant.check()
        fd = os.open(
            stage,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
            0o600,
        )
        try:
            with os.fdopen(fd, "wb") as out:
                if _opened(fd) != stage:
                    raise ScopeError()
                out.write(encoded)
                out.flush()
                os.fsync(fd)
            self.grant.check()
            if (
                digest(_verified_bytes(self.grant, stage, MAX_OUTPUT)) != expected
                or not authorize()
            ):
                raise ScopeError()
            self.grant.check()
            _publish_new(stage, target)
            return self._verify(op, expected, name)
        finally:
            self.grant.check()
            stage.unlink(missing_ok=True)


class _Tool(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Search(_Tool):
    tool: Literal["search"]
    query: str = Field(min_length=1, max_length=2048)
    scope: Literal["project", "memory", "all"] = "all"
    limit: int = Field(ge=1, le=15, default=5)


class Read(_Tool):
    tool: Literal["read"]
    id: str = Field(min_length=1, max_length=64)
    version: str
    start: int = Field(ge=0)
    end: int = Field(gt=0)


class Create(_Tool):
    tool: Literal["create_artifact"]
    content: str = Field(min_length=1, max_length=MAX_OUTPUT)


REQUEST = TypeAdapter(Annotated[Search | Read | Create, Field(discriminator="tool")])


def publication_recorded(memory: Memory, operation_id: str) -> bool:
    """A verified journal entry denotes a charged operation, not proof of current content."""
    return memory.db.execute(
        "SELECT 1 FROM mem_artifacts WHERE operation=? AND state='verified'",
        (digest(operation_id.encode()),),
    ).fetchone() is not None


def execute(
    memory: Memory,
    request: dict,
    *,
    operation_id: str | None = None,
    authorize: Callable[[], bool] = lambda: True,
) -> dict:
    """Only the coordinator may grant a publication operation ID."""
    try:
        parsed = REQUEST.validate_python(request)
        if not authorize():
            raise ScopeError()
        if isinstance(parsed, Search):
            result: object = memory.recall(
                parsed.query, parsed.limit, scope=parsed.scope
            )
        elif isinstance(parsed, Read):
            result = memory.read(parsed.id)
            if (result["version"], result["start"], result["end"]) != (
                parsed.version,
                parsed.start,
                parsed.end,
            ):
                raise ScopeError()
        elif operation_id is not None:
            result = memory.publish(operation_id, parsed.content, authorize=authorize)
        else:
            raise ScopeError()
        return {"ok": True, "observation": result, "error": None, "retryable": False}
    except ScopeError:
        code = "denied"
    except (ValidationError, ValueError):
        code = "invalid"
    except (OSError, sqlite3.Error):
        code = "io"
    return {"ok": False, "observation": None, "error": code, "retryable": code == "io"}
