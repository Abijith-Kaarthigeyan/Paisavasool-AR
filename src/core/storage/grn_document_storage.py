from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import cast

from src.config.settings import settings


class GrnDocumentStorage(ABC):
    @abstractmethod
    def write_bytes(self, relative_path: str, data: bytes) -> None: ...

    @abstractmethod
    def read_bytes(self, relative_path: str) -> bytes: ...

    @abstractmethod
    def exists(self, relative_path: str) -> bool: ...


class LocalGrnDocumentStorage(GrnDocumentStorage):
    def __init__(self, root_dir: str) -> None:
        self._root = Path(root_dir)

    def _resolve(self, relative_path: str) -> Path:
        return self._root / relative_path

    def write_bytes(self, relative_path: str, data: bytes) -> None:
        destination = self._resolve(relative_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)

    def read_bytes(self, relative_path: str) -> bytes:
        return self._resolve(relative_path).read_bytes()

    def exists(self, relative_path: str) -> bool:
        return self._resolve(relative_path).is_file()


class GcsGrnDocumentStorage(GrnDocumentStorage):
    def __init__(self, bucket_name: str, prefix: str) -> None:
        from google.cloud import storage

        self._client = storage.Client()
        self._bucket = self._client.bucket(bucket_name)
        self._prefix = prefix.strip("/")

    def _blob_name(self, relative_path: str) -> str:
        return f"{self._prefix}/{relative_path}".lstrip("/")

    def write_bytes(self, relative_path: str, data: bytes) -> None:
        blob = self._bucket.blob(self._blob_name(relative_path))
        blob.upload_from_string(data, content_type="application/pdf")

    def read_bytes(self, relative_path: str) -> bytes:
        blob = self._bucket.blob(self._blob_name(relative_path))
        return cast(bytes, blob.download_as_bytes())

    def exists(self, relative_path: str) -> bool:
        blob = self._bucket.blob(self._blob_name(relative_path))
        return cast(bool, blob.exists())


def get_grn_document_storage() -> GrnDocumentStorage:
    if settings.STORAGE_BACKEND == "gcs":
        if not settings.GCS_BUCKET:
            raise ValueError("GCS_BUCKET is required when STORAGE_BACKEND=gcs")
        return GcsGrnDocumentStorage(settings.GCS_BUCKET, settings.GCS_GRN_PREFIX)
    return LocalGrnDocumentStorage(settings.GRN_DOCUMENT_STORAGE_DIR)


def safe_grn_filename(file_name: str) -> str:
    """Sanitize an upload filename for use in a storage object path."""
    base = file_name.replace("\\", "/").split("/")[-1].strip()
    cleaned = "".join(c if c.isalnum() or c in "._-" else "_" for c in base)
    return (cleaned[:200] if cleaned else "document.pdf")
