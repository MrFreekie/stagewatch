"""Amplifier passwords, kept in their own file (mode 0600) and never in the config, a backup, a diagnostics
file or any page. The admin page can only set or remove one; it is shown back only as "set / not set".
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

FILE_NAME = "la_amp_credentials.json"
MAX_LEN = 128


class CredentialStore:
    def __init__(self, folder: Path) -> None:
        self.path = Path(folder) / FILE_NAME

    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def get(self, amp_id: str) -> tuple[str, str] | None:
        e = self._load().get(amp_id)
        if isinstance(e, dict) and isinstance(e.get("user"), str) and isinstance(e.get("password"), str):
            return e["user"], e["password"]
        return None

    def has(self, amp_id: str) -> bool:
        return self.get(amp_id) is not None

    def set(self, amp_id: str, user: str, password: str) -> None:
        if not user or len(user) > MAX_LEN or len(password) > MAX_LEN:
            raise ValueError("user name or password not usable")
        data = self._load()
        data[amp_id] = {"user": user, "password": password}
        self._write(data)

    def remove(self, amp_id: str) -> None:
        data = self._load()
        if data.pop(amp_id, None) is not None:
            self._write(data)

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".la_amp_")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                os.fchmod(f.fileno(), 0o600)
                json.dump(data, f)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
