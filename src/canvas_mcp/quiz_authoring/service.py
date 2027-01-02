"""Bound service. No quiz action accepts arbitrary files, URLs, publication or grade settings."""

from __future__ import annotations

from ..course_history.journal import Hold, Run, require
from . import api, transfer
from .profile import Profile, Row


class QuizService:
    def __init__(self, profile: Profile, *, write_enabled: bool = False):
        self.profile = profile
        self.write_enabled = write_enabled
        self.export_enabled = False

    async def export(self, course_id: str, digest: str | None = None) -> Row:
        from . import audit

        return await audit.execute(
            self.profile, course_id, digest, enabled=self.export_enabled
        )

    async def execute(
        self, course_id: str, unit: int, part: str, preview_sha256: str | None = None
    ) -> Row:
        p = self.profile
        action = "quiz_submit" if preview_sha256 is not None else "quiz_inspect"
        try:
            p.target(course_id, unit)
            require(part in ("common", "review"), "INVALID_PART")
            if preview_sha256 is not None:
                require(self.write_enabled, "OPERATOR_REQUIRED")
            with Run(p.root) as run, run.stage(action, f"{unit}/{part}") as e:
                data = p.data(unit)
                snap = await api.inventory(p, unit)
                status = api.summary(snap, unit)
                info = await transfer.transition(
                    p, run, data, part, snap, preview_sha256
                )
                ok = info["status"] == "VERIFIED"
                pending = info["status"] == "PENDING"
                e.reason = info.get("reason")
                e.finish(
                    "HELD"
                    if info["status"] == "HELD"
                    else "PENDING"
                    if pending
                    else "COMPLETE",
                    "VERIFIED" if ok else "PENDING" if pending else "UNVERIFIED",
                    {**status["counts"], "verified": int(ok)},
                )
                if not preview_sha256 and info["status"] == "PREVIEW":
                    info["inventory"] = status
                return info
        except Hold as exc:
            return {
                "status": "UNKNOWN" if exc.uncertain else "HELD",
                "reason": exc.code,
            }
        except BlockingIOError:
            return {"status": "HELD", "reason": "ANOTHER_CALL_IN_PROGRESS"}
        except Exception:
            return {
                "status": "UNKNOWN" if preview_sha256 else "HELD",
                "reason": "INSPECT_JOURNAL",
            }
