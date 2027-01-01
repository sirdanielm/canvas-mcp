"""Only operator-pinned local data can enter a quiz authoring operation."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..course_history.api import numeric
from ..course_history.journal import load, private_dir, require
from ..mirror.core import ORIGIN, encoded, sha

Row = dict[str, Any]


@dataclass(frozen=True)
class Profile:
    root: Path
    course: str
    code: str
    term: str
    actor: str
    source: Path
    digest: str
    units: tuple[int, ...]

    @classmethod
    def read(cls, filename: Path) -> Profile:
        private_dir(filename.parent)
        require(
            filename.is_absolute()
            and not filename.stat().st_mode & 0o077
            and filename.stat().st_uid == os.getuid(),
            "PRIVATE_PROFILE_REQUIRED",
        )
        cfg = load(filename)
        require(cfg["schema"] == 1 and cfg["origin"] == ORIGIN, "WRONG_ORIGIN")
        for k in ("source_sha256", "actor"):
            require(re.fullmatch("[0-9a-f]{64}", cfg[k]), "INVALID_DIGEST")
        units = cfg["units"]
        require(
            type(units) is list
            and 0 < len(units) <= 24
            and all(type(n) is int and 1 <= n <= 999 for n in units)
            and len(set(units)) == len(units),
            "INVALID_UNITS",
        )
        require(type(cfg["code"]) is str and cfg["code"].strip(), "MISSING_COURSE_CODE")
        return cls(
            filename.parent / "quiz-state",
            numeric(cfg["course"]),
            cfg["code"],
            numeric(cfg["term"]),
            cfg["actor"],
            Path(cfg["source"]),
            cfg["source_sha256"],
            tuple(units),
        )

    def target(self, course: str, unit: int) -> None:
        require(
            course == self.course and type(unit) is int and unit in self.units,
            "OUTSIDE_OPERATOR_SCOPE",
        )

    def data(self, unit: int) -> Row:
        path = self.source
        require(
            path.is_absolute()
            and path.resolve() == path
            and path.is_file()
            and path.stat().st_uid == os.getuid()
            and not path.stat().st_mode & 0o077
            and path.stat().st_size <= 32 * 1024**2,
            "PRIVATE_SOURCE_REQUIRED",
        )
        raw = path.read_bytes()
        require(sha(raw) == self.digest, "CHANGED_SOURCE")
        source = json.loads(raw)
        require(
            source["status"] == "LOCAL_DRAFT"
            and source["schema"] == "chemistry.common-bank.v2",
            "DRAFT_SOURCE_REQUIRED",
        )
        matches = [u for u in source["units"] if u["unit"] == unit]
        require(len(matches) == 1 and unit in self.units, "UNIT_MISMATCH")
        row = matches[0]
        q = row["quiz"]
        require(
            q["published"] is False
            and q["assignment_published"] is False
            and q["post_to_sis"] is False
            and all(
                q[k] is None
                for k in ("due_at", "available_from", "available_until", "module_item")
            ),
            "UNPUBLISHED_UNDATED_ONLY",
        )
        require(
            q["shuffle_questions"] is True
            and q["shuffle_answers"] is True
            and q["show_correct_answers"] is False
            and q["allowed_attempts"] == -1
            and q["scoring_policy"] == "keep_highest"
            and q["calculator_type"] == "scientific"
            and q["points"] == 30
            and q["questions"] == 15
            and q["groups"]
            == [
                {
                    "kind": kind,
                    "bank": row["banks"][kind],
                    "draw": draw,
                    "each": 2,
                    "replace": False,
                }
                for kind, draw in (("mc", 13), ("formula", 2))
            ],
            "UNSUPPORTED_QUIZ_SETTINGS",
        )
        return dict(row)

    def scope_digest(self) -> str:
        return sha(
            encoded(
                [self.course, self.code, self.term, self.actor, self.digest, self.units]
            )
        )
