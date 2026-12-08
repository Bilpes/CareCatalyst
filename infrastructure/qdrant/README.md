# Qdrant infrastructure

The `carecatalyst_chunks` collection is created by the one-shot `migrator`
container via `apps.api.bootstrap --init-qdrant` (idempotent; 409 = already
exists is treated as success). Collection name, vector size and distance
metric come from `.env` (`QDRANT_COLLECTION`, `QDRANT_VECTOR_SIZE`) and the
compose environment.

Phase 2 (document intelligence) owns chunk upserts, payload indexes and the
ACL filter rules; until then Qdrant runs, is health-checked and reported in
`/health`, but stores no production vectors.
