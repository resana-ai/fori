import hashlib
import io
import zipfile
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import structlog
from sqlalchemy import delete as sql_delete
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core import audit, outbox
from resana_core.crypto import sign_url_params, verify_url_params
from resana_core.errors import ProblemError, invalid, not_found
from resana_core.kit.ids import new_id
from resana_core.models import DsrRequest, StoredFile, User
from resana_core.providers.scanner import ScannerUnavailableError
from resana_core.providers.storage import StorageError
from resana_core.runtime import Runtime

log = structlog.get_logger(__name__)

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
TYPE_ALIASES = {
    "text/rtf": "application/rtf",
    "image/heif": "image/heic",
    "audio/x-wav": "audio/wav",
    "audio/mp3": "audio/mpeg",
    "audio/x-m4a": "audio/mp4",
    "application/csv": "text/csv",
}
HEIC_BRANDS = {b"heic", b"heix", b"heim", b"heis", b"mif1", b"msf1"}
AUDIO_BRANDS = {b"M4A ", b"M4B ", b"mp42", b"isom", b"dash"}
TEXT_TYPES = ("text/calendar", "text/html", "application/json", "text/csv")
CORE_TYPES = frozenset({"application/json", "text/html"})


def upload_types(rt: Runtime) -> frozenset[str]:
    """What people and products may upload (``CORE_UPLOAD_TYPES``)."""
    return frozenset(t.lower() for t in rt.settings.upload_types)


UPLOAD_TTL = timedelta(minutes=15)


class RetentionError(RuntimeError):
    """Some files whose retention ended could not be removed from object storage."""


def sniff(data: bytes, declared: str) -> str | None:
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[4:8] == b"ftyp" and data[8:12] in HEIC_BRANDS:
        return "image/heic"
    if data[4:8] == b"ftyp" and data[8:12] in AUDIO_BRANDS and declared.startswith("audio/"):
        return "audio/mp4"
    if data.startswith(b"OggS"):
        return "audio/ogg"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    if data.startswith(b"ID3") or data[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg"
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        return "audio/webm" if declared.startswith("audio/") else "video/webm"
    if data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "application/msword"
    if data.lstrip().startswith(b"{\\rtf"):
        return "application/rtf"
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                names = set(archive.namelist())
        except zipfile.BadZipFile:
            return None
        if "word/document.xml" in names:
            return DOCX
        return XLSX if "xl/workbook.xml" in names else "application/zip"
    if b"\x00" in data[:4096]:
        return None
    try:
        data[:65536].decode("utf-8")
    except UnicodeDecodeError:
        return None
    base = TYPE_ALIASES.get(declared.split(";")[0].strip().lower(), declared.split(";")[0].strip())
    if base in TEXT_TYPES:
        return base
    return "text/plain"


def _storage_key(org_id: str | None, file_id: str) -> str:
    now = datetime.now(UTC)
    return f"{org_id or 'public'}/{now:%Y/%m}/{file_id}"


def signed_url(rt: Runtime, file_id: str, ttl_seconds: int = 300, *, download: bool = False) -> str:
    params = sign_url_params(f"get:{file_id}", ttl_seconds, purpose="file-url")
    if download:
        params["dl"] = "1"
    return f"{rt.settings.public_url.rstrip('/')}/platform/v1/files/{file_id}/content?{urlencode(params)}"


def upload_url(rt: Runtime, file_id: str) -> str:
    params = sign_url_params(f"put:{file_id}", int(UPLOAD_TTL.total_seconds()), purpose="file-url")
    return f"{rt.settings.public_url.rstrip('/')}/platform/v1/files/{file_id}/content?{urlencode(params)}"


def check_signature(file_id: str, *, action: str, exp: str, sig: str) -> bool:
    return verify_url_params(f"{action}:{file_id}", exp, sig, purpose="file-url")


async def create_upload(
    session: AsyncSession,
    rt: Runtime,
    *,
    org_id: str | None,
    product: str,
    name: str,
    content_type: str,
    size: int,
    owner_user_id: str | None = None,
    purpose: str | None = None,
) -> tuple[StoredFile, str]:
    base = content_type.split(";")[0].strip().lower()
    base = TYPE_ALIASES.get(base, base)
    if base not in upload_types(rt):
        raise ProblemError(415, "unsupported_media_type", f"{base} files are not accepted")
    if size <= 0 or size > rt.settings.max_upload_bytes:
        raise ProblemError(
            413, "too_large", "the file is too large", max_bytes=rt.settings.max_upload_bytes
        )
    now = datetime.now(UTC)
    file_id = new_id("file")
    stored = StoredFile(
        id=file_id,
        org_id=org_id,
        product=product,
        owner_user_id=owner_user_id,
        name=(name or "file").replace("/", "_").replace("\\", "_")[:255],
        declared_type=base,
        content_type=base,
        declared_size=size,
        size=0,
        storage_key=_storage_key(org_id, file_id),
        scan_status="awaiting_upload",
        created_at=now,
        upload_expires_at=now + UPLOAD_TTL,
        purpose=(purpose or "")[:80] or None,
    )
    session.add(stored)
    await session.flush()
    return stored, upload_url(rt, file_id)


async def upload_direct(
    session: AsyncSession,
    rt: Runtime,
    *,
    org_id: str | None,
    product: str,
    name: str,
    content_type: str,
    data: bytes,
    owner_user_id: str | None = None,
    purpose: str | None = None,
) -> StoredFile:
    """Store a file sent in one multipart request (Niroo, Pazira, Ahanroba parse)."""
    if not data:
        raise invalid("the file is empty")
    declared = content_type
    if declared.split(";")[0].strip().lower() in ("", "application/octet-stream"):
        declared = sniff(data, "application/octet-stream") or declared
    stored, _ = await create_upload(
        session,
        rt,
        org_id=org_id,
        product=product,
        name=name,
        content_type=declared,
        size=len(data),
        owner_user_id=owner_user_id,
        purpose=purpose,
    )
    await receive_content(session, rt, stored, data)
    await session.flush()
    return stored


def scan_verdict(rt: Runtime, stored: StoredFile) -> str:
    """``clean``, ``infected`` or ``pending`` (Pazira). A file Core did not scan because no
    scanner is configured counts as clean only where the operator does not require scanning."""
    if stored.scan_status in ("clean", "infected"):
        return stored.scan_status
    if stored.scan_status == "not_scanned" and not rt.settings.require_malware_scan:
        return "clean"
    return "pending"


async def scan_bytes(rt: Runtime, data: bytes) -> dict[str, Any]:
    """Scan without storing (Ahanroba imports): ``{verdict, signature, engine}``."""
    if rt.scanner is None:
        if rt.settings.require_malware_scan:
            raise ProblemError(503, "scanner_unavailable", "malware scanning is not configured")
        return {"verdict": "not_scanned", "signature": None, "engine": None}
    try:
        result = await rt.scanner.scan(data)
    except ScannerUnavailableError as exc:
        raise ProblemError(
            503, "scanner_unavailable", "the malware scanner is unavailable"
        ) from exc
    if result.status == "error":
        raise ProblemError(503, "scanner_unavailable", "the malware scanner failed")
    return {"verdict": result.status, "signature": result.detail, "engine": result.engine}


async def _scan(rt: Runtime, stored: StoredFile, data: bytes) -> None:
    if rt.scanner is None:
        stored.scan_status = "not_scanned"
        stored.scan_engine = None
        return
    try:
        result = await rt.scanner.scan(data)
    except ScannerUnavailableError as exc:
        log.warning("files.scanner_unavailable", file_id=stored.id, error=str(exc))
        stored.scan_status = "queued"
        return
    stored.scan_status = result.status if result.status != "error" else "queued"
    stored.scan_engine = result.engine
    stored.scan_detail = result.detail


async def receive_content(
    session: AsyncSession, rt: Runtime, stored: StoredFile, data: bytes
) -> StoredFile:
    if stored.uploaded_at is not None:
        raise ProblemError(409, "already_uploaded", "this upload ticket was already used")
    if stored.upload_expires_at < datetime.now(UTC):
        raise ProblemError(410, "upload_expired", "the upload ticket has expired")
    if not data:
        raise invalid("the file is empty")
    if len(data) > rt.settings.max_upload_bytes:
        raise ProblemError(
            413, "too_large", "the file is too large", max_bytes=rt.settings.max_upload_bytes
        )
    actual = sniff(data, stored.declared_type)
    if actual is None or actual not in upload_types(rt):
        raise ProblemError(
            415, "unsupported_media_type", "the file content is not an accepted type"
        )
    if (
        stored.declared_type in upload_types(rt)
        and actual != stored.declared_type
        and actual != "text/plain"
    ):
        log.info(
            "files.type_corrected", file_id=stored.id, declared=stored.declared_type, actual=actual
        )
    stored.content_type = actual
    await _finalize(session, rt, stored, data)
    return stored


async def _finalize(session: AsyncSession, rt: Runtime, stored: StoredFile, data: bytes) -> None:
    stored.size = len(data)
    stored.sha256 = hashlib.sha256(data).hexdigest()
    try:
        await rt.storage.put(stored.storage_key, data, content_type=stored.content_type)
    except StorageError as exc:
        raise ProblemError(503, "storage_unavailable", "file storage is not available") from exc
    stored.uploaded_at = datetime.now(UTC)
    await _scan(rt, stored, data)
    if stored.scan_status != "queued":
        await outbox.emit(
            session,
            "core.file.scanned",
            key=stored.id,
            org_id=stored.org_id,
            data={
                "file_id": stored.id,
                "scan_status": stored.scan_status,
                "product": stored.product,
            },
        )


async def store_bytes(
    session: AsyncSession,
    rt: Runtime,
    *,
    org_id: str | None,
    product: str,
    name: str,
    content_type: str,
    data: bytes,
    owner_user_id: str | None = None,
    retain_days: int | None = None,
) -> StoredFile:
    base = content_type.split(";")[0].strip().lower()
    if base not in upload_types(rt) | CORE_TYPES:
        raise ProblemError(415, "unsupported_media_type", f"{base} files are not accepted")
    now = datetime.now(UTC)
    file_id = new_id("file")
    stored = StoredFile(
        id=file_id,
        org_id=org_id,
        product=product,
        owner_user_id=owner_user_id,
        name=name.replace("/", "_")[:255],
        declared_type=base,
        content_type=base,
        declared_size=len(data),
        size=len(data),
        storage_key=_storage_key(org_id, file_id),
        scan_status="awaiting_upload",
        created_at=now,
        upload_expires_at=now,
        retain_until=now + timedelta(days=retain_days) if retain_days else None,
    )
    session.add(stored)
    await _finalize(session, rt, stored, data)
    await session.flush()
    return stored


async def load(session: AsyncSession, file_id: str) -> StoredFile:
    stored = await session.get(StoredFile, file_id)
    if stored is None or stored.deleted_at is not None:
        raise not_found("file")
    return stored


async def read(rt: Runtime, stored: StoredFile) -> bytes:
    if stored.uploaded_at is None:
        raise ProblemError(409, "not_uploaded", "the file has not been uploaded yet")
    if stored.scan_status == "infected":
        raise ProblemError(451, "infected", "the file was blocked by the malware scanner")
    try:
        return await rt.storage.get(stored.storage_key)
    except StorageError as exc:
        raise ProblemError(404, "not_found", "file content not found") from exc


def info(stored: StoredFile) -> dict[str, Any]:
    status = stored.scan_status
    exposed = {"awaiting_upload": "pending", "queued": "pending"}.get(status, status)
    return {
        "id": stored.id,
        "name": stored.name,
        "content_type": stored.content_type,
        "size": stored.size,
        "sha256": stored.sha256 or "",
        "scan_status": exposed,
        "uploaded_at": stored.uploaded_at.isoformat() if stored.uploaded_at else None,
        "org_id": stored.org_id,
        "product": stored.product,
        "purpose": stored.purpose,
    }


async def delete(session: AsyncSession, rt: Runtime, stored: StoredFile) -> None:
    if stored.deleted_at is not None:
        return
    stored.deleted_at = datetime.now(UTC)
    try:
        await rt.storage.delete(stored.storage_key)
    except StorageError:
        log.warning("files.delete_failed", file_id=stored.id)


async def scan_queued(rt: Runtime, *, limit: int = 10) -> int:
    if rt.scanner is None:
        return 0
    handled = 0
    async with rt.sessionmaker() as session, session.begin():
        rows = (
            await session.scalars(
                select(StoredFile)
                .where(StoredFile.scan_status == "queued", StoredFile.deleted_at.is_(None))
                .order_by(StoredFile.created_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for stored in rows:
            try:
                data = await rt.storage.get(stored.storage_key)
            except StorageError:
                stored.scan_status = "error"
                continue
            await _scan(rt, stored, data)
            if stored.scan_status == "queued":
                break
            handled += 1
            await outbox.emit(
                session,
                "core.file.scanned",
                key=stored.id,
                org_id=stored.org_id,
                data={
                    "file_id": stored.id,
                    "scan_status": stored.scan_status,
                    "product": stored.product,
                },
            )
    return handled


async def purge_expired(rt: Runtime, *, now: datetime | None = None, batch: int = 100) -> int:
    """The scheduler's retention job: files whose ``retain_until`` has passed (data exports are
    kept 30 days) are deleted for good. The bytes go first and then the row, so a storage failure
    leaves the row to retry on the next run. Rows another replica holds are skipped. Each batch
    writes one audit entry with counts only."""
    moment = now or datetime.now(UTC)
    purged = 0
    failed: list[str] = []
    while True:
        async with rt.sessionmaker() as session, session.begin():
            rows = (
                await session.scalars(
                    select(StoredFile)
                    .where(StoredFile.retain_until <= moment, StoredFile.id.not_in(failed))
                    .order_by(StoredFile.retain_until)
                    .limit(batch)
                    .with_for_update(skip_locked=True)
                )
            ).all()
            if not rows:
                break
            gone: list[str] = []
            size = 0
            for stored in rows:
                try:
                    await rt.storage.delete(stored.storage_key)
                except Exception:
                    log.exception("files.purge_failed", file_id=stored.id)
                    failed.append(stored.id)
                    continue
                gone.append(stored.id)
                size += stored.size
            if not gone:
                continue
            # nothing keeps pointing at a file that no longer exists
            await session.execute(
                update(DsrRequest)
                .where(DsrRequest.export_file_id.in_(gone))
                .values(export_file_id=None)
            )
            await session.execute(
                update(User)
                .where(User.default_resume_file_id.in_(gone))
                .values(default_resume_file_id=None)
            )
            await session.execute(sql_delete(StoredFile).where(StoredFile.id.in_(gone)))
            await audit.record(
                session,
                org_id=None,
                product="core",
                actor={"type": "system", "id": "retention"},
                action="files.purged",
                meta={"files": len(gone), "bytes": size},
            )
            purged += len(gone)
    if purged:
        log.info("files.purged", files=purged)
    if failed:
        # the others went through; failing the run counts it in core_scheduler_job_runs_total
        raise RetentionError(f"{len(failed)} expired files could not be deleted: {failed}")
    return purged
