"""Atomic, revision-checked storage for ``project.json``.

This fixes the two storage defects the audit found in TT_AutoManga
(non-atomic truncate-in-place writes and lost updates between writers)
while keeping MangaForce's atomic-write discipline.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from mangaforce_core.models import Project


class RevisionConflict(RuntimeError):
    """Raised when saving on top of a revision that is no longer current."""


class ProjectStore:
    """Load/save one project file with compare-and-swap on ``revision``."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    @property
    def _lock_path(self) -> Path:
        return self.path.with_name(self.path.name + ".lock")

    @contextmanager
    def _locked(self, timeout: float = 5.0) -> Iterator[None]:
        """Best-effort cross-process lock via an exclusive lock file."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + timeout
        fd: int | None = None
        while fd is None:
            try:
                fd = os.open(self._lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"timed out locking {self.path}") from None
                time.sleep(0.02)
        try:
            yield
        finally:
            os.close(fd)
            self._lock_path.unlink(missing_ok=True)

    def load(self) -> Project:
        data = json.loads(self.path.read_text(encoding="utf-8"))
        return Project.from_dict(data)

    def _current_revision(self) -> int | None:
        if not self.path.exists():
            return None
        return self.load().revision

    def save(self, project: Project, expected_revision: int) -> int:
        """Save ``project`` iff the file is still at ``expected_revision``.

        For a new file pass ``expected_revision=-1``. On success the project
        revision becomes ``expected_revision + 1`` and that value is returned.
        A stale writer gets :class:`RevisionConflict` and nothing is written.
        """
        project.validate()
        with self._locked():
            current = self._current_revision()
            expected_current = None if expected_revision < 0 else expected_revision
            if current != expected_current:
                raise RevisionConflict(
                    f"{self.path} is at revision {current}, "
                    f"but save expected {expected_current}; reload before saving"
                )
            project.revision = expected_revision + 1
            payload = json.dumps(project.to_dict(), ensure_ascii=False, indent=2) + "\n"
            tmp_path = self.path.with_name(f".{self.path.name}.tmp-{os.getpid()}")
            try:
                with open(tmp_path, "w", encoding="utf-8") as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp_path, self.path)
            finally:
                tmp_path.unlink(missing_ok=True)
            return project.revision
