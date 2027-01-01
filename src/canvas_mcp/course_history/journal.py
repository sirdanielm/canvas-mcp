"""Private, append-only receipts. Course metadata stays outside the event stream."""

from __future__ import annotations

import fcntl
import os
import re
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, BinaryIO

from ..mirror.core import now, private_write, read_json, sha


class Hold(Exception):
    """A bounded, non-sensitive disposition code."""

    def __init__(self, code: str, *, uncertain: bool = False) -> None:
        self.code = code if re.fullmatch(r"[A-Z0-9_]{1,64}", code) else "UNEXPECTED"
        self.uncertain = uncertain
        super().__init__(self.code)


def require(condition: object, reason: str) -> None:
    if not condition:
        raise Hold(reason)


def private_dir(path: Path) -> None:
    path = path.absolute()
    require(".." not in path.parts and path == path.resolve(), "UNSAFE_DIRECTORY")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = path.stat()
    require(
        st.st_uid == os.getuid() and not st.st_mode & 0o077,
        "PRIVATE_DIRECTORY_REQUIRED",
    )


def load(path: Path) -> dict[str, Any]:
    require(
        path.absolute() == path.resolve()
        and not path.is_symlink()
        and path.is_file()
        and path.stat().st_size <= 32 * 1024**2,
        "INVALID_RECORD",
    )
    value = read_json(path)
    require(type(value) is dict, "INVALID_RECORD")
    return dict(value)


def save(path: Path, value: dict[str, Any]) -> None:
    private_dir(path.parent)
    private_write(path, value)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Event:
    def __init__(self, stage: str, key: str, attempt: int) -> None:
        self.started = now()
        self.clock = time.monotonic()
        self.stage = stage
        self.key = key
        self.attempt = attempt
        self.reason: str | None = None
        self.finish("RUNNING", "PENDING", {})

    def finish(self, status: str, readback: str, coverage: dict[str, int]) -> None:
        self.status = status
        self.readback = readback
        self.coverage = coverage


class Run:
    """Serialize local invocations and retain incomplete dispatches across restarts."""

    def __init__(self, root: Path) -> None:
        self.root = root.absolute()
        self.started = now()
        self.clock = time.monotonic()
        self.sequence = uuid.uuid4().hex
        self.lock: BinaryIO

    def __enter__(self) -> Run:
        private_dir(self.root)
        self.lock = os.fdopen(
            os.open(self.root / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600),
            "rb+",
        )
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            record = self.root / "run.json"
            if not record.exists():
                save(
                    record,
                    {"schema": 1, "id": uuid.uuid4().hex, "started": self.started},
                )
            meta = load(record)
            self.id = meta["id"]
            self.run_started = meta["started"]
            private_dir(self.root / "events")
            self.serial = max(
                (int(p.stem) for p in (self.root / "events").glob("*.json")), default=0
            )
            self.attempts: dict[str, int] = {}
            for path in (self.root / "events").glob("*.json"):
                old = load(path)
                key = old["checkpoint"]
                self.attempts[key] = max(self.attempts.get(key, 0), old["attempt"])
            return self
        except BaseException:
            self.lock.close()
            raise

    def __exit__(self, *args: object) -> None:
        self.lock.close()

    def emit(self, event: Event, phase: str) -> None:
        at = now()
        clock = time.monotonic()
        self.serial += 1
        complete = phase == "END"
        needs_review = event.status in ("HELD", "ERROR", "UNKNOWN")
        save(
            self.root / "events" / f"{self.serial:08d}.json",
            {
                "schema": "course-history-event-v1",
                "event_id": uuid.uuid4().hex,
                "run_id": self.id,
                "sequence_id": self.sequence,
                "stage": event.stage,
                "phase": phase,
                "attempt": event.attempt,
                "checkpoint": event.key,
                "mode": "NO_MODEL",
                "effective_mode": "NO_MODEL",
                "utc_at": at,
                "run_started_at": self.run_started,
                "execution_started_at": self.started,
                "stage_started_at": event.started,
                "stage_finished_at": at if complete else None,
                "elapsed_ms": round((clock - event.clock) * 1000) if complete else None,
                "execution_elapsed_ms": round((clock - self.clock) * 1000),
                "run_elapsed_ms": round(
                    (
                        datetime.fromisoformat(at)
                        - datetime.fromisoformat(self.run_started)
                    ).total_seconds()
                    * 1000
                ),
                "waiting_ms": None,
                "stage_status": event.status,
                "reason": event.reason,
                "next_action": "RECONCILE"
                if needs_review
                else (
                    "CONTINUE" if not complete or event.status == "PENDING" else None
                ),
                "receipt_state": "RECORDED" if complete else "STARTED",
                "readback_state": event.readback,
                "coverage": event.coverage,
                "usage": {
                    "scope": "local_course_tools_only",
                    "provenance": "NO_MODEL_PATH",
                    "new_provider_calls": 0,
                    "new_input_tokens": 0,
                    "new_output_tokens": 0,
                    "new_estimated_cost_usd": 0,
                    "billed_cost_usd": None,
                    "billing_tags": None,
                },
            },
        )

    @contextmanager
    def stage(self, name: str, scope: str = "all") -> Iterator[Event]:
        key = sha(f"{self.id}/{name}/{scope}".encode())
        self.attempts[key] = self.attempts.get(key, 0) + 1
        event = Event(name, key, self.attempts[key])
        self.emit(event, "START")
        try:
            yield event
            require(event.status != "RUNNING", "RESULT_MISSING")
        except Hold as exc:
            event.reason = exc.code
            event.finish(
                "UNKNOWN" if exc.uncertain else "HELD", "UNVERIFIED", {"held": 1}
            )
            raise
        except BaseException:
            event.reason = "CHECK_SAVED_INTENT"
            event.finish("UNKNOWN", "UNVERIFIED", {"unknown": 1})
            raise
        finally:
            self.emit(event, "END")
