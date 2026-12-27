from __future__ import annotations

import os
from pathlib import Path

from backend.app.core.config import settings


class SubmissionFileStore:
    """Private local storage for original, unmodified client uploads."""

    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root or settings.submission_storage_dir).expanduser().resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)

    def put(self, submission_id: str, extension: str, content: bytes) -> str:
        name = f"{submission_id}.{extension.lower()}"
        path = self.root / name
        descriptor = os.open(
            path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
        )
        try:
            with os.fdopen(descriptor, "wb") as output:
                output.write(content)
                output.flush()
                os.fsync(output.fileno())
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return name

    def delete(self, storage_key: str) -> None:
        path = (self.root / storage_key).resolve()
        if path.parent != self.root:
            raise ValueError("Invalid submission storage key.")
        path.unlink(missing_ok=True)
