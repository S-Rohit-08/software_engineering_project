from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from threading import Lock

from cryptography.fernet import Fernet, InvalidToken

from app.schemas import Project


class ProjectStore:
    def __init__(self) -> None:
        self.root = Path(os.getenv("APP_DATA_DIR", "data"))
        self.root.mkdir(parents=True, exist_ok=True)
        key = os.getenv("APP_DATA_ENCRYPTION_KEY")
        try:
            self._cipher = Fernet(key.encode("ascii")) if key else None
        except (ValueError, UnicodeEncodeError) as exc:
            raise RuntimeError("APP_DATA_ENCRYPTION_KEY must be a valid Fernet key.") from exc
        self._lock = Lock()

    def _path_for(self, project_id: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{12}", project_id):
            raise KeyError(project_id)
        return self.root / f"{project_id}.json"

    def save(self, project: Project) -> None:
        path = self._path_for(project.id)
        payload = project.model_dump_json(indent=2).encode("utf-8")
        if self._cipher:
            payload = b"FINREQ1\n" + self._cipher.encrypt(payload)
        temporary_path = None
        with self._lock:
            try:
                with tempfile.NamedTemporaryFile(mode="wb", dir=self.root, prefix=f".{project.id}.", suffix=".tmp", delete=False) as temporary:
                    temporary_path = Path(temporary.name)
                    temporary.write(payload)
                    temporary.flush()
                    os.fsync(temporary.fileno())
                os.replace(temporary_path, path)
            finally:
                if temporary_path is not None and temporary_path.exists():
                    temporary_path.unlink()

    def get(self, project_id: str) -> Project:
        path = self._path_for(project_id)
        if not path.exists():
            raise KeyError(project_id)
        original_payload = path.read_bytes()
        payload = original_payload
        marker = b"FINREQ1\n"
        if payload.startswith(marker):
            if self._cipher is None:
                raise RuntimeError("This project is encrypted; configure APP_DATA_ENCRYPTION_KEY to read it.")
            try:
                payload = self._cipher.decrypt(payload[len(marker):])
            except InvalidToken as exc:
                raise RuntimeError("Project data could not be decrypted with the configured key.") from exc
        project = Project.model_validate_json(payload)
        # Migrate legacy local JSON the first time it is read with encryption enabled.
        if self._cipher and not original_payload.startswith(marker):
            self.save(project)
        return project

    def delete(self, project_id: str) -> None:
        path = self._path_for(project_id)
        with self._lock:
            if not path.exists():
                raise KeyError(project_id)
            path.unlink()

    def export(self, project: Project) -> dict:
        return json.loads(project.model_dump_json())
