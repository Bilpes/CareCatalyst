"""Document ingestion pipeline seam (Phase 2: document intelligence).

Phase 1 stores documents immutably and defers parsing. This package is the
explicit seam where Phase 2 lands: parser registry, OCR fallback, chunking,
embedding generation and Qdrant upserts (blueprint v1.1 sections 3 and 10).
It intentionally ships empty — no fake parsing in Phase 1.
"""

from __future__ import annotations

# Parser registry is populated in Phase 2. Empty means "no parser available
# yet", which the ingestion workflow reports honestly as pending_parsing.
PARSERS: dict[str, str] = {}

__all__ = ["PARSERS"]
