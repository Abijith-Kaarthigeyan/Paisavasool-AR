"""Unit tests for GrnBatchService create + UNLINKED success path helpers."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from src.core.services.grn_batch_service import GrnBatchService


@pytest.mark.asyncio
async def test_create_upload_batch_persists_files_and_commits():
    batch_id = uuid4()
    batch = SimpleNamespace(id=batch_id)
    batch_repo = MagicMock()
    batch_repo.create_batch = AsyncMock(return_value=batch)
    batch_repo.create_batch_file = AsyncMock()
    batch_repo.commit = AsyncMock()

    audit = MagicMock()
    audit.log_action = AsyncMock()

    service = GrnBatchService(batch_repo, audit)
    result = await service.create_upload_batch(
        file_name="grn.pdf",
        files_data=[("grn.pdf", b"%PDF-1.4")],
        uploaded_by=uuid4(),
    )

    assert result == batch_id
    batch_repo.create_batch.assert_awaited_once()
    batch_repo.create_batch_file.assert_awaited_once()
    audit.log_action.assert_awaited_once()
    batch_repo.commit.assert_awaited_once()


def test_extract_zip_files_returns_pdfs_only():
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.pdf", b"%PDF-a")
        zf.writestr("notes.txt", b"ignore")
        zf.writestr("folder/b.pdf", b"%PDF-b")
    files = GrnBatchService.extract_zip_files(buf.getvalue())
    names = {name for name, _ in files}
    assert names == {"a.pdf", "b.pdf"}


@pytest.mark.asyncio
async def test_get_batch_grns_returns_repository_rows():
    batch_id = uuid4()
    grns = [SimpleNamespace(id=uuid4(), status="UNLINKED")]
    batch_repo = MagicMock()
    batch_repo.get_by_id = AsyncMock(
        return_value=SimpleNamespace(
            id=batch_id,
            status="COMPLETED",
            uploaded_at=None,
            files=[],
        )
    )
    batch_repo.get_batch_grns = AsyncMock(return_value=grns)
    service = GrnBatchService(batch_repo, MagicMock())

    with patch.object(service, "_reconcile_stuck_batch", new=AsyncMock()):
        result = await service.get_batch_grns(batch_id)

    assert result == grns
    batch_repo.get_batch_grns.assert_awaited_once_with(batch_id)
