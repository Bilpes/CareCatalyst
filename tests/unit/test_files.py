"""Unit tests: file validation, immutability, duplicate hashes, redaction."""

from __future__ import annotations

import io

import pytest

from services.audit.recorder import redact_details
from services.storage import files as storage

ALLOWED = ["pdf", "docx", "xlsx", "pptx", "txt", "md", "csv"]


def test_validate_upload_accepts_pdf():
    ext = storage.validate_upload(
        filename="rfp.pdf", size=100, allowed_extensions=ALLOWED,
        max_size_mb=50, first_bytes=b"%PDF-1.7 binary...",
    )
    assert ext == "pdf"


def test_validate_upload_rejects_wrong_magic_bytes():
    with pytest.raises(storage.FileValidationError, match="PDF signature"):
        storage.validate_upload(
            filename="rfp.pdf", size=100, allowed_extensions=ALLOWED,
            max_size_mb=50, first_bytes=b"not a pdf at all",
        )


def test_validate_upload_rejects_fake_docx():
    with pytest.raises(storage.FileValidationError, match="ZIP/OOXML"):
        storage.validate_upload(
            filename="spec.docx", size=100, allowed_extensions=ALLOWED,
            max_size_mb=50, first_bytes=b"%PDF-nope",
        )


def test_validate_upload_rejects_disallowed_extension():
    with pytest.raises(storage.FileValidationError, match="not allowed"):
        storage.validate_upload(
            filename="run.exe", size=100, allowed_extensions=ALLOWED,
            max_size_mb=50, first_bytes=b"MZ",
        )


def test_validate_upload_rejects_oversize():
    with pytest.raises(storage.FileValidationError, match="MB limit"):
        storage.validate_upload(
            filename="big.pdf", size=51 * 1024 * 1024,
            allowed_extensions=ALLOWED, max_size_mb=50,
            first_bytes=b"%PDF-",
        )


def test_validate_upload_rejects_invalid_utf8_text():
    with pytest.raises(storage.FileValidationError, match="UTF-8"):
        storage.validate_upload(
            filename="notes.txt", size=64, allowed_extensions=ALLOWED,
            max_size_mb=50, first_bytes=b"\xff\xfeabc",
        )


def test_validate_upload_rejects_nul_bytes_in_text():
    with pytest.raises(storage.FileValidationError, match="NUL"):
        storage.validate_upload(
            filename="notes.txt", size=64, allowed_extensions=ALLOWED,
            max_size_mb=50, first_bytes=b"abc\x00def",
        )


def test_safe_filename_blocks_traversal():
    assert storage.safe_filename("../../etc/passwd") == "passwd"
    assert storage.safe_filename("C:\\Users\\x\\rfp.pdf") == "rfp.pdf"
    assert storage.safe_filename("rfp\x00.pdf") == "rfp.pdf"


def test_spool_and_commit_is_immutable(tmp_path):
    content = b"SYNTHETIC / TEST DATA - hello world"
    digest, size, first, tmp = storage.spool_upload(io.BytesIO(content),
                                                     str(tmp_path))
    assert size == len(content)
    assert first.startswith(b"SYNTH")
    key = "opp/doc/v1/file.txt"
    storage.commit_spooled(tmp, str(tmp_path), key)
    stored = tmp_path / key
    assert stored.read_bytes() == content

    # A second commit to the same key must fail (immutability).
    digest2, _, _, tmp2 = storage.spool_upload(io.BytesIO(content),
                                               str(tmp_path))
    with pytest.raises(storage.FileValidationError, match="immutable"):
        storage.commit_spooled(tmp2, str(tmp_path), key)
    assert storage.verify_checksum(str(tmp_path), key, digest)


def test_spool_empty_file_rejected(tmp_path):
    with pytest.raises(storage.FileValidationError):
        storage.spool_upload(io.BytesIO(b""), str(tmp_path))


def test_verify_checksum_detects_tampering(tmp_path):
    content = b"SYNTHETIC / TEST DATA"
    _, _, _, tmp = storage.spool_upload(io.BytesIO(content), str(tmp_path))
    storage.commit_spooled(tmp, str(tmp_path), "k/v1/f.txt")
    assert not storage.verify_checksum(str(tmp_path), "k/v1/f.txt",
                                       "0" * 64)


def test_audit_details_redaction():
    cleaned = redact_details({
        "password": "hunter2",
        "api_token": "abc",
        "Authorization": "Bearer x",
        "email": "user@example.com",
        "note": "visible",
    })
    assert cleaned["password"] == "[REDACTED]"
    assert cleaned["api_token"] == "[REDACTED]"
    assert cleaned["email"] == "user@example.com"
    assert cleaned["note"] == "visible"
