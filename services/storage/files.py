"""Immutable file storage for source documents.

Uploads are validated (extension, size, magic bytes), stored immutably under a
content-addressed storage key and identified by SHA-256 checksum for integrity
and duplicate detection (blueprint sections 6 and 8).
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

CHUNK = 64 * 1024

# extension -> (sniff function, human label)
_ZIP_MAGIC = b"PK\x03\x04"


class FileValidationError(ValueError):
    """Upload rejected by validation rules."""


def safe_filename(name: str) -> str:
    """Basename only, control characters removed, length capped."""
    name = os.path.basename((name or "").replace("\\", "/"))
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()
    if not name:
        raise FileValidationError("Filename is empty or invalid.")
    if len(name) > 200:
        stem, dot, ext = name.rpartition(".")
        name = f"{stem[: 200 - len(ext) - 1]}.{ext}" if dot else name[:200]
    return name


def validate_upload(*, filename: str, size: int, allowed_extensions: list[str],
                    max_size_mb: int, first_bytes: bytes) -> str:
    """Validate extension, size and signature. Returns the lowercase extension.

    The malware-scanner hook is intentionally a separate concern: today the
    configured scanner is "none" (validation only); an approved scanner can be
    wired in before Phase 2 ingestion without changing callers.
    """
    ext = os.path.splitext(filename)[1].lower().lstrip(".")
    if ext not in allowed_extensions:
        raise FileValidationError(
            f"File extension '.{ext}' is not allowed. "
            f"Allowed: {', '.join(allowed_extensions)}."
        )
    if size <= 0:
        raise FileValidationError("File is empty.")
    if size > max_size_mb * 1024 * 1024:
        raise FileValidationError(f"File exceeds the {max_size_mb} MB limit.")

    if ext == "pdf":
        if not first_bytes.startswith(b"%PDF-"):
            raise FileValidationError("File claims to be a PDF but has no PDF signature.")
    elif ext in {"docx", "xlsx", "pptx"}:
        if not first_bytes.startswith(_ZIP_MAGIC):
            raise FileValidationError(
                f"File claims to be .{ext} but has no ZIP/OOXML signature."
            )
    elif ext in {"txt", "md", "csv"}:
        sample = first_bytes[: 64 * 1024]
        if b"\x00" in sample:
            raise FileValidationError("Text file contains NUL bytes (not valid text).")
        try:
            sample.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise FileValidationError("Text file is not valid UTF-8.") from exc
    return ext


def sha256_stream(fileobj) -> tuple[str, int, bytes]:
    """Stream a file object: returns (sha256 hex, size, first 16 bytes)."""
    h = hashlib.sha256()
    size = 0
    first = b""
    while True:
        block = fileobj.read(CHUNK)
        if not block:
            break
        if size == 0:
            first = block[:16]
        h.update(block)
        size += len(block)
    return h.hexdigest(), size, first


def storage_key(*, opportunity_id: str, document_id: str, version: int,
                filename: str) -> str:
    """Content layout: {opportunity_id}/{document_id}/v{version}/{filename}."""
    return f"{opportunity_id}/{document_id}/v{version}/{filename}"


def spool_upload(fileobj, tmp_dir: str) -> tuple[str, int, bytes, str]:
    """Stream an upload to a temporary file while hashing it.

    Returns (sha256 hex, size, first 16 bytes, tmp path). The caller validates
    the file, then commits it with commit_spooled(); on any rejection the
    caller must discard the temp file. Streaming to disk avoids buffering
    large uploads in API memory.
    """
    import tempfile

    Path(tmp_dir).mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=tmp_dir, prefix=".upload-")
    h = hashlib.sha256()
    size = 0
    first = b""
    try:
        with os.fdopen(fd, "wb") as tmp:
            while True:
                block = fileobj.read(CHUNK)
                if not block:
                    break
                if size == 0:
                    first = block[:16]
                h.update(block)
                size += len(block)
                tmp.write(block)
    except BaseException:
        Path(tmp_path).unlink(missing_ok=True)
        raise
    if size == 0:
        Path(tmp_path).unlink(missing_ok=True)
        raise FileValidationError("File is empty.")
    return h.hexdigest(), size, first, tmp_path


def commit_spooled(tmp_path: str, storage_root: str, key: str) -> int:
    """Move a spooled upload into its immutable final location.

    Uses link+unlink so the final path is created exclusively: if the target
    already exists the operation fails — stored documents are immutable.
    """
    final = Path(storage_root) / key
    final.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(tmp_path, final)
    except FileExistsError as exc:
        raise FileValidationError(
            "Target path already exists; documents are immutable "
            "(a changed document must be stored as a new version)."
        ) from exc
    finally:
        Path(tmp_path).unlink(missing_ok=True)
    return final.stat().st_size


def discard_spooled(tmp_path: str | None) -> None:
    if tmp_path:
        Path(tmp_path).unlink(missing_ok=True)


def save_immutable(storage_root: str, key: str, fileobj) -> int:
    """Write a file to an exclusive-create path. Fails if it already exists:
    stored documents are immutable; a changed document is a new version."""
    path = Path(storage_root) / key
    path.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with open(path, "xb") as out:
        while True:
            block = fileobj.read(CHUNK)
            if not block:
                break
            out.write(block)
            written += len(block)
    return written


def open_document(storage_root: str, key: str) -> Path:
    path = Path(storage_root) / key
    if not path.is_file():
        raise FileNotFoundError(f"Stored document not found: {key}")
    return path


def verify_checksum(storage_root: str, key: str, expected_sha256: str) -> bool:
    path = open_document(storage_root, key)
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(CHUNK)
            if not block:
                break
            h.update(block)
    return h.hexdigest() == expected_sha256
